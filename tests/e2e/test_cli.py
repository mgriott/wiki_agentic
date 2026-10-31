"""CLI de punta a punta con el contenedor real (SQLite, FTS5, disco) y Docling simulado."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import yaml
from typer.testing import CliRunner

from tests.fakes.docling_server import FakeDoclingState, ScriptedConversion, create_fake_docling
from tests.fixtures import generators as gen
from wiki_agentica.adapters.inbound.cli.app import build_cli
from wiki_agentica.adapters.outbound.docling_serve.client import DoclingServeConverter
from wiki_agentica.application.ports import DocumentConverter
from wiki_agentica.bootstrap.container import Container
from wiki_agentica.bootstrap.settings import Settings
from wiki_agentica.domain.pages import PAGE_BREAK_MARKER

MD = (
    f"## Sección 1\n\n{gen.INFORME_P1}\n\n{PAGE_BREAK_MARKER}\n\n## Sección 2\n\n{gen.INFORME_P2}\n"
)


class _TestContainer(Container):
    docling: FakeDoclingState

    def docling_converter(self) -> DocumentConverter:
        transport = httpx.ASGITransport(app=create_fake_docling(self.docling))
        return DoclingServeConverter(
            "http://docling.test", self.clock, poll_interval_s=0.01, transport=transport
        )


@pytest.fixture
def cli(tmp_path: Path):
    container = _TestContainer(Settings(data_dir=tmp_path / "data"))
    container.docling = FakeDoclingState(default=ScriptedConversion(MD))
    container.prepare_storage()
    app = build_cli(
        container.run_health, container.wiki_app, container.events.add_listener, "default"
    )
    runner = CliRunner()
    return lambda *args: runner.invoke(app, list(args))


def test_ingest_search_validate_reindex(cli, tmp_path: Path) -> None:
    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    sha = cli("sha256", str(pdf)).output.strip()
    result = cli("ingest", str(pdf), "--expect-sha256", sha)
    assert result.exit_code == 0, result.output
    assert "PUBLISHED" in result.output
    assert "EXTRACTED" in result.output  # eventos en vivo

    found = cli("search", "costes logísticos")
    assert "DOC-000001@v1#c0001" in found.output
    assert "pág. 2" in found.output
    before = found.output

    assert cli("validate-corpus").exit_code == 0
    reindexed = cli("reindex")
    assert "Reindexados 1" in reindexed.output
    assert cli("search", "costes logísticos").output == before  # determinista

    jobs = cli("jobs")
    assert "PUBLISHED" in jobs.output and "informe.pdf" in jobs.output

    dup = cli("ingest", str(pdf))
    # ya publicado: se omite por hash antes de copiar o convertir (ingesta por lotes)
    assert dup.exit_code == 0 and "sin cambios: DOC-000001" in dup.output

    md = tmp_path / "data/workspaces/default/knowledge/DOC-000001.md"
    md.write_text(md.read_text() + "manipulado\n")
    broken = cli("validate-corpus")
    assert broken.exit_code == 1
    assert "content: el SHA-256" in broken.output


def test_errors_are_reported(cli, tmp_path: Path) -> None:
    assert cli("job", "JOB-NOEXISTE").exit_code == 2
    legacy = tmp_path / "viejo.xls"
    legacy.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600)
    result = cli("ingest", str(legacy))
    assert result.exit_code == 2  # rechazo inmediato, sin crear trabajo (igual que HTTP 415)
    assert ".docx" in result.output


def test_eval_writes_a_reproducible_run(cli, tmp_path: Path) -> None:
    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    assert cli("ingest", str(pdf)).exit_code == 0
    dataset = tmp_path / "ds.yaml"
    dataset.write_text(
        "- id: q1\n  question: costes logísticos\n  type: single_fact\n"
        "  evidence: [{doc_id: DOC-000001, quote: reducción de costes logísticos}]\n"
        "- id: q2\n  question: ¿Quién fundó Rapture?\n  type: unanswerable\n",
        encoding="utf-8",
    )
    runs = tmp_path / "runs"
    result = cli("eval", str(dataset), "--runs-dir", str(runs), "--name", "base")
    assert result.exit_code == 0, result.output
    assert "mrr                    1.0" in result.output
    (run_dir,) = runs.iterdir()
    assert run_dir.name.endswith("-base")
    import json

    config = json.loads((run_dir / "config.json").read_text())
    assert config["retrieval"]["strategy"] == "bm25-fts5"
    assert config["documents"]["DOC-000001"]["version"] == 1
    assert json.loads((run_dir / "summary.json").read_text())["skipped_unanswerable"] == ["q2"]
    assert json.loads((run_dir / "items.json").read_text())[0]["first_rank"] == 1


def test_eval_answers_requires_an_llm(cli, tmp_path: Path) -> None:
    dataset = tmp_path / "ds.yaml"
    dataset.write_text("- id: q1\n  question: x\n  type: unanswerable\n", encoding="utf-8")
    result = cli("eval", str(dataset), "--answers")
    assert result.exit_code != 0
    assert "necesita un LLM" in result.output


def test_obsidian_vault_preserves_user_properties_and_body(cli, tmp_path: Path) -> None:
    import yaml

    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    assert cli("ingest", str(pdf)).exit_code == 0
    ws = tmp_path / "data/workspaces/default"
    page = ws / "knowledge/DOC-000001.md"
    text = page.read_text()
    assert text.startswith('---\nid: "DOC-000001"\n')
    assert "> Original: [informe.pdf](../sources/DOC-000001/" in text
    searched = cli("search", "costes logísticos").output

    # en Obsidian: el usuario agrega etiquetas y pisa una clave del sistema
    text = text.replace('type: "document"\n', 'type: "otro"\ntags:\n  - finanzas\n  - "2024"\n', 1)
    page.write_text(text)
    (ws / "notes").mkdir(exist_ok=True)
    (ws / "notes/resumen.md").write_text(
        "Ver [informe](../knowledge/DOC-000001.md) y [perdido](../knowledge/DOC-000099.md).\n"
    )
    result = cli("vault")
    assert result.exit_code == 0, result.output
    assert "se restauraron las claves del sistema type" in result.output
    assert "enlace roto en notes/resumen.md: ../knowledge/DOC-000099.md" in result.output
    text = page.read_text()
    assert 'type: "document"' in text and 'tags: ["finanzas", "2024"]' in text
    meta = yaml.safe_load((ws / "metadata/DOC-000001.yaml").read_text())
    assert meta["user"] == {"tags": ["finanzas", "2024"]}
    index = (ws / "index.md").read_text()
    assert "[resumen.md](notes/resumen.md)" in index and "## Enlaces rotos" in index
    assert "[original](sources/DOC-000001/" in index

    # el cuerpo canónico no cambió: validación, reindexado y búsqueda idénticos
    assert cli("validate-corpus").exit_code == 0
    assert cli("reindex").exit_code == 0
    assert cli("search", "costes logísticos").output == searched
    assert cli("vault").output.startswith("1 páginas, 0 reescritas")  # idempotente

    # una edición manual del cuerpo no se pisa (queda para F2-E4)
    page.write_text(page.read_text().replace("costes logísticos", "costes LOGÍSTICOS", 1))
    assert "no se sobrescribe" in cli("vault").output
    assert "costes LOGÍSTICOS" in page.read_text()
    assert cli("validate-corpus").exit_code == 1


def test_new_version_of_a_wrapped_page_indexes_only_the_body(cli, tmp_path: Path) -> None:
    import sqlite3

    assert cli("ingest", str(gen.make_pdf(tmp_path / "v1.pdf"))).exit_code == 0
    page = tmp_path / "data/workspaces/default/knowledge/DOC-000001.md"
    page.write_text(
        page.read_text().replace(
            'verification: "verified"\n', 'verification: "verified"\ntags: ["mío"]\n'
        )
    )
    v2 = gen.make_pdf(tmp_path / "v2.pdf", pages=(gen.INFORME_P1 + " Revisado.", gen.INFORME_P2))
    result = cli("ingest", str(v2), "--replaces", "DOC-000001")
    assert result.exit_code == 0 and "PUBLISHED" in result.output, result.output
    text = page.read_text()
    assert (
        "version: 2" in text and 'tags: ["mío"]' in text
    )  # se conservan las propiedades del usuario
    db = sqlite3.connect(tmp_path / "data/db/index.sqlite")
    contents = [r[0] for r in db.execute("SELECT content FROM chunks WHERE doc_id='DOC-000001'")]
    assert contents and not any("wiki:header" in c or 'id: "DOC' in c for c in contents)
    assert (
        db.execute("SELECT count(*) FROM relations WHERE kind='explicit_link'").fetchone()[0] == 0
    )
    assert cli("validate-corpus").exit_code == 0


def _published_page(cli, tmp_path: Path) -> Path:
    assert cli("ingest", str(gen.make_pdf(tmp_path / "informe.pdf"))).exit_code == 0
    return tmp_path / "data/workspaces/default/knowledge/DOC-000001.md"


def test_manual_edit_is_published_as_new_version(cli, tmp_path: Path) -> None:
    import json

    import yaml

    page = _published_page(cli, tmp_path)
    extra = "Informe de gestión anual (resumen ejecutivo revisado)."
    page.write_text(page.read_text().replace("Informe de gestión anual.", extra, 1))
    assert "DOC-000001" not in cli("search", "resumen ejecutivo").output  # aún no publicado
    result = cli("sync")
    assert result.exit_code == 0 and "PUBLISHED" in result.output, result.output

    found = cli("search", "resumen ejecutivo").output
    assert "DOC-000001@v2#c0000" in found
    assert "pág. 2" in cli("search", "costes logísticos").output  # la página 2 sigue siendo la 2
    ws = tmp_path / "data/workspaces/default"
    meta = yaml.safe_load((ws / "metadata/DOC-000001.yaml").read_text())
    assert meta["version"]["number"] == 2 and meta["version"]["supersedes"] == 1
    assert meta["edit"]["edited_by"] == "human" and meta["edit"]["previous_version"] == 1
    assert "manual_edit" in meta["content"]["normalization"]
    diff = json.loads((tmp_path / "data" / meta["edit"]["report"]).read_text())["diff"]
    assert extra in diff and "(publicado)" in diff
    assert "version: 2" in page.read_text()
    assert (ws / "artifacts/DOC-000001/v2.published.md").is_file()
    assert cli("validate-corpus").exit_code == 0
    assert "Sin ediciones nuevas" in cli("sync").output  # idempotente


def test_destructive_edit_is_not_published_and_never_lost(cli, tmp_path: Path) -> None:
    page = _published_page(cli, tmp_path)
    text = page.read_text()
    gutted = text.replace(gen.INFORME_P2.split(":")[1].strip(), "")
    gutted = gutted.replace("facturación consolidada alcanzó 1250 millones durante 2024", "x")
    page.write_text(gutted)
    result = cli("sync")
    assert result.exit_code == 0, result.output
    assert "PUBLISHED" not in result.output
    assert "NEEDS_REVIEW" in result.output or "QUARANTINED" in result.output
    # el chat y la búsqueda siguen con la versión 1
    assert "DOC-000001@v1#c0000" in cli("search", "facturación consolidada").output
    # la edición sigue en el archivo: nunca se pisa
    assert page.read_text() == gutted
    assert "ya tiene un trabajo" in cli("sync").output  # no se reencola en bucle


def test_edit_that_contradicts_the_original_needs_review(cli, tmp_path: Path) -> None:
    import re

    page = _published_page(cli, tmp_path)
    page.write_text(page.read_text().replace("1250 millones", "1260 millones", 1))
    result = cli("sync")
    assert "NEEDS_REVIEW" in result.output  # la cifra ya no coincide con el original
    job_id = re.search(r"(JOB-\w+): NEEDS_REVIEW", result.output).group(1)
    assert "DOC-000001@v1#c0000" in cli("search", "facturación consolidada").output
    approved = cli("review", job_id, "--approve", "--reviewer", "ana")
    assert "PUBLISHED" in approved.output, approved.output
    found = cli("search", "facturación consolidada").output
    assert "1260 millones" in found and "DOC-000001@v2#c0000" in found
    assert cli("validate-corpus").exit_code == 0


def test_ingest_folder_mixed_formats_and_skip_known(cli, tmp_path: Path) -> None:
    folder = tmp_path / "entrada"
    (folder / "sub").mkdir(parents=True)
    gen.make_pdf(folder / "informe.pdf")
    (folder / "nota.md").write_text(
        "# Nota de proyecto\n\nEl presupuesto de logística se revisa cada trimestre.\n"
    )
    (folder / "sub" / "apuntes.txt").write_text(
        "Apuntes de la reunión\n\nSe acordó medir la latencia de la búsqueda.\n"
    )
    (folder / ".oculto.md").write_text("# no se ingiere\n")

    first = cli("ingest", str(folder), "--recursive")
    assert first.exit_code == 0, first.output
    assert "Resumen (3 archivos): PUBLISHED: 3" in first.output
    assert first.output.count("Recibido: ") == 3
    assert first.output.count("Convertido por Docling") == 1  # solo el PDF pasó por Docling
    assert first.output.count("Convertido sin Docling") == 2

    meta_dir = tmp_path / "data/workspaces/default/metadata"
    tools = sorted(
        yaml.safe_load(p.read_text())["ingestion"]["tool"] for p in meta_dir.glob("DOC-*.yaml")
    )
    assert tools == ["docling-serve", "native", "native"]

    again = cli("ingest", str(folder), "-r")
    assert again.exit_code == 0
    assert "Resumen (3 archivos): omitidos: 3" in again.output
    assert "Recibido: " not in again.output  # ni staging ni trabajo nuevo

    assert "DOC-" in cli("search", "latencia").output


def test_validate_corpus_survives_broken_yaml_and_reports_layout(cli, tmp_path: Path) -> None:
    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    assert cli("ingest", str(pdf)).exit_code == 0
    meta_dir = tmp_path / "data/workspaces/default/metadata"
    good = meta_dir / "DOC-000001.yaml"
    (meta_dir / "DOC-000009.yaml").write_text("id: [sin cerrar\n")
    (meta_dir / "DOC-000008.yaml").write_text("- una lista\n")
    # copia manual con otro nombre: id ≠ archivo y mismo original que DOC-000001
    copy = yaml.safe_load(good.read_text())
    copy["id"] = "DOC-000002"
    (meta_dir / "DOC-000003.yaml").write_text(yaml.safe_dump(copy, allow_unicode=True))

    result = cli("validate-corpus")
    assert result.exit_code == 1
    out = result.output
    assert "DOC-000009.yaml" in out and "YAML ilegible" in out
    assert "DOC-000008.yaml" in out and "no es un mapa" in out
    assert "DOC-000003.yaml no corresponde al id DOC-000002" in out
    assert "4 documentos revisados, 3 con errores" in out
    # los demás comandos que leen metadatos tampoco se caen
    assert cli("reindex").exit_code == 0


def test_validate_corpus_warns_on_duplicate_original(cli, tmp_path: Path) -> None:
    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    assert cli("ingest", str(pdf)).exit_code == 0
    ws = tmp_path / "data/workspaces/default"
    meta = yaml.safe_load((ws / "metadata/DOC-000001.yaml").read_text())
    # duplicado coherente en disco (como si alguien copiara el documento a mano)
    for src, dst in (("sources", "sources"), ("artifacts", "artifacts")):
        old = ws / src / "DOC-000001"
        if old.exists():
            (ws / dst / "DOC-000002").mkdir(parents=True)
            for f in old.iterdir():
                (ws / dst / "DOC-000002" / f.name).write_bytes(f.read_bytes())
    (ws / "knowledge/DOC-000002.md").write_bytes((ws / "knowledge/DOC-000001.md").read_bytes())
    text = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False).replace(
        "DOC-000001", "DOC-000002"
    )
    (ws / "metadata/DOC-000002.yaml").write_text(text)

    result = cli("validate-corpus")
    assert "advertencia: mismo original" in result.output, result.output
    assert "2 solo con advertencias" in result.output
    assert result.exit_code == 0  # una advertencia no es un error


def test_classification_and_search_filters(cli, tmp_path: Path) -> None:
    pdf = gen.make_pdf(tmp_path / "informe.pdf")
    note = tmp_path / "costes.md"
    note.write_text("# Costes\n\nLos costes logísticos del proyecto bajaron en marzo.\n")
    assert cli("ingest", str(pdf)).exit_code == 0
    secret = cli("ingest", str(note), "--classification", "confidential")
    assert secret.exit_code == 0, secret.output
    bad = cli("ingest", str(gen.make_pdf(tmp_path / "x.pdf", ("x",))), "--classification", "top")
    assert bad.exit_code == 2 and "clasificación no válida" in bad.output

    both = cli("search", "costes logísticos").output
    assert "DOC-000001" in both and "DOC-000002" in both
    assert "· informe.pdf" in both and "· costes.md" in both  # archivo original en cada resultado
    md_only = cli("search", "costes logísticos", "--format", "markdown").output
    assert "DOC-000002" in md_only and "DOC-000001" not in md_only
    internal = cli("search", "costes logísticos", "--classification", "internal").output
    assert "DOC-000001" in internal and "DOC-000002" not in internal
    assert "Sin resultados" in cli("search", "costes", "--since", "2999-01-01").output
    assert cli("search", "costes", "--format", "exe").exit_code == 2
