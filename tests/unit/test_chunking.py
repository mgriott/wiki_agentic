from __future__ import annotations

import json
from pathlib import Path

from wiki_agentica.domain.chunking import STRATEGY, chunk_markdown
from wiki_agentica.domain.markdown import normalize_markdown
from wiki_agentica.domain.models import Chunk
from wiki_agentica.domain.pages import split_page_markers
from wiki_agentica.domain.provenance import build_provenance
from wiki_agentica.domain.states import LocatorKind, SourceFormat

SHA = "a" * 64
NO_PROV = build_provenance(None, SourceFormat.MARKDOWN)


def _chunks(md: str, max_chars: int = 1800) -> list[Chunk]:
    return chunk_markdown(
        md,
        doc_id="DOC-000001",
        version=1,
        source_sha256=SHA,
        provenance=NO_PROV,
        max_chars=max_chars,
    )


DOC = """Preámbulo sin encabezado.

# Informe

Introducción del informe.

## Vacía

## Resultados

Párrafo de resultados.

```python
# no es encabezado

x = 1
```

### Detalle

| a | b |
|---|---|
| 1 | 2 |
"""


def test_sections_heading_paths_and_offsets() -> None:
    chunks = _chunks(DOC)
    assert [(c.section_id, c.heading_path) for c in chunks] == [
        ("s0001", ()),
        ("s0002", ("Informe",)),
        ("s0004", ("Informe", "Resultados")),  # s0003 "Vacía" no genera fragmento
        ("s0005", ("Informe", "Resultados", "Detalle")),
    ]
    for chunk in chunks:
        assert DOC[chunk.char_start : chunk.char_end] == chunk.content
        assert chunk.strategy == STRATEGY
    assert [c.chunk_id for c in chunks][:2] == ["DOC-000001@v1#c0000", "DOC-000001@v1#c0001"]
    assert "# no es encabezado" in chunks[2].content  # el bloque de código sigue entero
    assert chunks[0].locator.kind is LocatorKind.SECTION


def test_deterministic() -> None:
    assert _chunks(DOC) == _chunks(DOC)


def test_packing_respects_max_chars() -> None:
    paragraphs = "\n\n".join(f"Párrafo número {i} con algo de texto." for i in range(40))
    chunks = _chunks(f"# T\n\n{paragraphs}\n", max_chars=300)
    assert len(chunks) > 3
    assert all(len(c.content) <= 300 for c in chunks)
    assert {c.section_id for c in chunks} == {"s0001"}


def test_long_paragraph_split_by_sentences() -> None:
    sentence = "Esta es una oración bastante larga sobre ventas y costes. "
    md = "# T\n\n" + sentence * 30 + "\n"
    chunks = _chunks(md, max_chars=400)
    assert len(chunks) > 1
    assert all(len(c.content) <= 400 for c in chunks)
    assert all(c.content.rstrip().endswith(".") for c in chunks[1:-1])


def test_big_table_split_by_rows_repeating_header() -> None:
    rows = "\n".join(f"| fila {i:03d} | {i * 10} |" for i in range(200))
    md = f"# Tabla\n\n| Región | Ventas |\n|---|---|\n{rows}\n"
    chunks = _chunks(md, max_chars=500)
    assert len(chunks) > 3
    for chunk in chunks:
        assert "| Región | Ventas |\n|---|---|\n" in chunk.content
        assert len(chunk.content) <= 500 + len("# Tabla\n\n")
    all_rows = [line for c in chunks for line in c.content.split("\n") if "fila" in line]
    assert len(all_rows) == 200  # ninguna fila perdida ni duplicada
    assert len(set(all_rows)) == 200


def test_image_only_section_is_skipped() -> None:
    chunks = _chunks("# A\n\n<!-- image -->\n\n# B\n\ntexto\n")
    assert [c.heading_path for c in chunks] == [("B",)]


def test_real_pdf_chunks_get_pages() -> None:
    data = json.loads((Path(__file__).parents[1] / "fixtures" / "docling" / "pdf.json").read_text())
    clean, page_map = split_page_markers(normalize_markdown(data["md"]).text)
    prov = build_provenance(data["json"], SourceFormat.PDF, page_map)
    chunks = chunk_markdown(
        clean, doc_id="DOC-000001", version=1, source_sha256=SHA, provenance=prov
    )
    assert [(c.heading_path, c.locator.pages) for c in chunks] == [
        (("Sección 1",), (1,)),
        (("Sección 2",), (2,)),
    ]
