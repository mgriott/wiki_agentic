"""Corpus en disco (§15.1) con escritura atómica (temporal + ``os.replace``)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import unicodedata
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import Any

from wiki_agentica.adapters.outbound.filesystem.vault_page import rewrite_page
from wiki_agentica.application.ports.storage import PageWriteResult
from wiki_agentica.domain.vault import body_sha256, compose_page, split_page

_UNSAFE_RE = re.compile(r"[^\w.\- ()\[\]]+", re.UNICODE)
MAX_NAME_CHARS = 150


def sanitize_filename(name: str) -> str:
    """Solo el nombre base, sin rutas, controles ni ``..``; conserva acentos y la extensión."""
    base = PurePosixPath(name.replace("\\", "/")).name
    base = unicodedata.normalize("NFC", base)
    base = "".join(ch for ch in base if unicodedata.category(ch)[0] != "C")
    base = _UNSAFE_RE.sub("_", base).strip(" .")
    if not base or set(base) <= {".", "_"}:
        return "archivo"
    if len(base) > MAX_NAME_CHARS:
        stem, dot, ext = base.rpartition(".")
        if dot and len(ext) <= 10:
            base = stem[: MAX_NAME_CHARS - len(ext) - 1] + "." + ext
        else:
            base = base[:MAX_NAME_CHARS]
    return base


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class FilesystemCorpusStore:
    """Implementa ``CorpusStore``. Todas las rutas devueltas son relativas a ``root``."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def _ws(self, workspace_id: str, *parts: str) -> PurePosixPath:
        return PurePosixPath("workspaces", sanitize_filename(workspace_id), *parts)

    def resolve(self, relative_path: str) -> Path:
        path = (self.root / relative_path).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError(f"ruta fuera de la raíz de datos: {relative_path}")
        return path

    def _write(self, rel: PurePosixPath, data: bytes) -> str:
        atomic_write_bytes(self.resolve(str(rel)), data)
        return str(rel)

    def stage_upload(self, workspace_id: str, job_id: str, filename: str, data: bytes) -> str:
        rel = self._ws(workspace_id, "staging", job_id, sanitize_filename(filename))
        return self._write(rel, data)

    def sha256(self, relative_path: str) -> str:
        return sha256_file(self.resolve(relative_path))

    def exists(self, relative_path: str) -> bool:
        return self.resolve(relative_path).is_file()

    def write_staging(self, workspace_id: str, job_id: str, name: str, data: bytes) -> str:
        return self._write(self._ws(workspace_id, "staging", job_id, sanitize_filename(name)), data)

    def read_text(self, relative_path: str) -> str:
        return self.resolve(relative_path).read_text(encoding="utf-8")

    def write_markdown(self, workspace_id: str, doc_id: str, content: str) -> str:
        rel = self._ws(workspace_id, "knowledge", f"{doc_id}.md")
        path = self.resolve(str(rel))
        current = split_page(path.read_text(encoding="utf-8")) if path.is_file() else None
        if current is not None and current.wrapped:
            page = compose_page(
                current.front_matter or "", current.header or "", content, current.related
            )
            return self._write(rel, page.encode())
        return self._write(rel, content.encode())

    def read_body(self, relative_path: str) -> str:
        return split_page(self.read_text(relative_path)).body

    def body_sha256(self, relative_path: str) -> str:
        return body_sha256(self.read_body(relative_path))

    def write_page(
        self,
        workspace_id: str,
        doc_id: str,
        system: Mapping[str, Any],
        header: str,
        related: str | None,
        expected_body_sha256: str,
    ) -> PageWriteResult:
        rel = self._ws(workspace_id, "knowledge", f"{doc_id}.md")
        current = self.resolve(str(rel)).read_text(encoding="utf-8")
        page, result = rewrite_page(current, system, header, related, expected_body_sha256)
        if page is not None:
            self._write(rel, page.encode())
        return result

    def _snapshot(self, workspace_id: str, doc_id: str, version: int) -> PurePosixPath:
        return self._ws(workspace_id, "artifacts", doc_id, f"v{version}.published.md")

    def write_snapshot(self, workspace_id: str, doc_id: str, version: int, body: str) -> str:
        return self._write(self._snapshot(workspace_id, doc_id, version), body.encode())

    def read_snapshot(self, workspace_id: str, doc_id: str, version: int) -> str | None:
        path = self.resolve(str(self._snapshot(workspace_id, doc_id, version)))
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def _summaries(
        self, workspace_id: str, doc_id: str, version: int, partial: bool = False
    ) -> PurePosixPath:
        suffix = ".partial" if partial else ""
        return self._ws(workspace_id, "artifacts", doc_id, f"v{version}.summaries{suffix}.json")

    def write_summaries(
        self,
        workspace_id: str,
        doc_id: str,
        version: int,
        summaries: Mapping[str, Any],
        *,
        partial: bool = False,
    ) -> str:
        data = json.dumps(summaries, ensure_ascii=False, indent=1).encode()
        return self._write(self._summaries(workspace_id, doc_id, version, partial), data)

    def read_summaries(
        self, workspace_id: str, doc_id: str, version: int, *, partial: bool = False
    ) -> dict[str, Any] | None:
        path = self.resolve(str(self._summaries(workspace_id, doc_id, version, partial)))
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None

    def discard_partial_summaries(self, workspace_id: str, doc_id: str, version: int) -> None:
        self.resolve(str(self._summaries(workspace_id, doc_id, version, True))).unlink(
            missing_ok=True
        )

    def list_notes(self, workspace_id: str) -> list[str]:
        notes = self.resolve(str(self._ws(workspace_id, "notes")))
        if not notes.is_dir():
            return []
        return sorted(
            str(p.relative_to(notes.parent).as_posix())
            for p in notes.rglob("*.md")
            if not any(part.startswith(".") for part in p.relative_to(notes).parts)
        )

    def read_markdown(self, workspace_id: str, doc_id: str) -> str:
        return self.resolve(str(self._ws(workspace_id, "knowledge", f"{doc_id}.md"))).read_text(
            encoding="utf-8"
        )

    def write_artifact(
        self, workspace_id: str, doc_id: str, sha12: str, artifact: Mapping[str, Any]
    ) -> str:
        rel = self._ws(workspace_id, "artifacts", doc_id, f"{sha12}.docling.json")
        return self._write(rel, json.dumps(artifact, ensure_ascii=False).encode())

    def read_artifact(self, relative_path: str) -> dict[str, Any]:
        data = json.loads(self.resolve(relative_path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"artefacto inválido: {relative_path}")
        return data

    def commit_source(
        self, workspace_id: str, doc_id: str, staging_path: str, original_name: str, sha12: str
    ) -> str:
        rel = self._ws(
            workspace_id, "sources", doc_id, f"{sha12}__{sanitize_filename(original_name)}"
        )
        target = self.resolve(str(rel))
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.tmp")
        shutil.copyfile(self.resolve(staging_path), tmp)
        tmp.replace(target)
        return str(rel)

    def quarantine(
        self,
        workspace_id: str,
        doc_id: str,
        sha12: str,
        staging_path: str,
        report: Mapping[str, Any],
    ) -> str:
        folder = self._ws(workspace_id, "quarantine", doc_id, sha12)
        source = self.resolve(staging_path)
        target_dir = self.resolve(str(folder))
        target_dir.mkdir(parents=True, exist_ok=True)
        if source.exists():
            source.replace(target_dir / source.name)
        data = json.dumps(report, ensure_ascii=False, indent=2, default=str).encode()
        atomic_write_bytes(target_dir / "report.json", data)
        return str(folder)

    def write_report(
        self, workspace_id: str, doc_id: str, job_id: str, report: Mapping[str, Any]
    ) -> str:
        rel = self._ws(workspace_id, "reports", doc_id, f"{job_id}.validation.json")
        data = json.dumps(report, ensure_ascii=False, indent=2, default=str).encode()
        return self._write(rel, data)

    def write_index_page(self, workspace_id: str, content: str) -> str:
        return self._write(self._ws(workspace_id, "index.md"), content.encode())

    def discard_staging(self, workspace_id: str, job_id: str) -> None:
        shutil.rmtree(self.resolve(str(self._ws(workspace_id, "staging", job_id))), True)
