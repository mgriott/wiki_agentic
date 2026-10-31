"""Nodos del grafo de ingesta (§11.3): funciones delgadas que usan puertos y dominio.

Reglas:
* Cada nodo deja el trabajo en un estado coherente y publica un ``JobEvent``.
* ``_advance`` es idempotente: si el proceso cae a mitad de un nodo y se reanuda desde el último
  checkpoint, el nodo se reejecuta sin violar la máquina de estados.
* ``review_gate`` no tiene efectos secundarios antes de ``interrupt()`` (se reejecuta al reanudar).
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from typing import Any

from langgraph.types import interrupt

from wiki_agentica.application import telemetry
from wiki_agentica.application.ingestion.deps import IngestionDeps
from wiki_agentica.application.ingestion.metadata import build_metadata
from wiki_agentica.application.ingestion.serialization import (
    chunk_from_dict,
    chunk_to_dict,
    dumps,
    plain,
    reference_from_dict,
    reference_to_dict,
)
from wiki_agentica.application.ingestion.state import IngestionState
from wiki_agentica.application.ports.conversion import ConversionError
from wiki_agentica.application.ports.search import IndexedDocument
from wiki_agentica.application.use_cases.relations import document_relations
from wiki_agentica.application.use_cases.vault import refresh_vault
from wiki_agentica.domain.chunking import STRATEGY, chunk_markdown
from wiki_agentica.domain.edits import remap_offsets, unified_diff
from wiki_agentica.domain.errors import DomainError
from wiki_agentica.domain.fidelity import assess_fidelity
from wiki_agentica.domain.markdown import (
    detect_language,
    extract_title,
    markdown_stats,
    normalize_markdown,
    structural_checks,
)
from wiki_agentica.domain.metadata import classification_of, schema_errors
from wiki_agentica.domain.models import (
    Chunk,
    Document,
    DocumentPaths,
    DocumentVersion,
    JobEvent,
    Relation,
)
from wiki_agentica.domain.pages import PageMap, split_page_markers
from wiki_agentica.domain.provenance import PAGINATED, build_provenance
from wiki_agentica.domain.states import (
    Classification,
    JobState,
    PublicationStatus,
    ReviewDecision,
    SourceFormat,
    ValidationDecision,
    ValidationStatus,
    Verification,
)
from wiki_agentica.domain.vault import body_sha256


class IngestionNodes:
    def __init__(self, deps: IngestionDeps) -> None:
        self.d = deps

    # -------------------------------------------------------------- utilidades

    async def _advance(
        self,
        job_id: str,
        target: JobState,
        message: str,
        data: dict[str, Any] | None = None,
        *,
        error: str | None = None,
    ) -> None:
        job = self.d.jobs.get(job_id)
        if job is None:
            raise DomainError(f"trabajo inexistente: {job_id}")
        now = self.d.clock.now()
        if job.state is not target:
            job = job.transition_to(target, now, error=error)
            self.d.jobs.update(job)
        event = JobEvent(job_id, now, target, message, plain(data or {}))
        self.d.jobs.append_event(event)
        await self.d.events.publish(event)

    async def _note(self, state: IngestionState, message: str, data: dict[str, Any]) -> None:
        """Evento informativo sin cambio de estado."""
        job = self.d.jobs.get(state["job_id"])
        assert job is not None
        event = JobEvent(job.job_id, self.d.clock.now(), job.state, message, plain(data))
        self.d.jobs.append_event(event)
        await self.d.events.publish(event)

    def _format(self, state: IngestionState) -> SourceFormat:
        return SourceFormat(state["detected_format"])

    def _staging(self, state: IngestionState, name: str, data: bytes) -> str:
        return self.d.corpus.write_staging(state["workspace_id"], state["job_id"], name, data)

    # -------------------------------------------------------------- register

    async def register(self, state: IngestionState) -> dict[str, Any]:
        job = self.d.jobs.get(state["job_id"])
        if job is None:
            raise DomainError(f"trabajo inexistente: {state['job_id']}")
        ws = state["workspace_id"]
        path = self.d.corpus.resolve(state["staging_path"])
        sha = self.d.corpus.sha256(state["staging_path"])
        size = path.stat().st_size
        detected = self.d.detector.detect(path, name_hint=state["original_name"])
        base: dict[str, Any] = {"sha256": sha, "size_bytes": size}

        expect = state.get("expect_sha256")
        if expect and expect.lower() != sha:
            return await self._reject(state, base, f"El hash no coincide: se esperaba {expect}.")
        reason = self.d.config.format_policy.rejection_reason(
            detected.format if detected else None, size
        )
        if reason or detected is None:
            return await self._reject(state, base, reason or "Formato no reconocido.")
        base |= {"detected_format": detected.format.value, "mime": detected.mime}
        if job.source_sha256 != sha:
            job = job.with_source_sha256(sha)
            self.d.jobs.update(job)

        # El mismo original en otro trabajo aún sin terminar (en cola, en curso o en revisión)
        active = next(
            (
                other
                for other in self.d.jobs.find_by_sha256(ws, sha)
                if other.job_id != job.job_id and not other.state.is_terminal
            ),
            None,
        )
        if active is not None:
            await self._advance(
                job.job_id,
                JobState.DUPLICATE,
                f"Duplicado de {active.job_id} ({active.state.value})",
                {"job_id": active.job_id, "state": active.state, "sha256": sha},
            )
            self.d.corpus.discard_staging(ws, job.job_id)
            return base | {"outcome": "end"}

        existing = self.d.documents.find_by_sha256(ws, sha)
        if existing is not None and existing.doc_id != job.doc_id:
            await self._advance(
                job.job_id,
                JobState.DUPLICATE,
                f"Duplicado de {existing.doc_id} v{existing.version}",
                {"doc_id": existing.doc_id, "version": existing.version, "sha256": sha},
            )
            self.d.corpus.discard_staging(ws, job.job_id)
            return base | {"outcome": "end", "doc_id": existing.doc_id}

        supersedes: int | None = None
        replaces = state.get("replaces_doc_id")
        inherited: str | None = None
        if existing is not None:  # reintento tras un commit previo de este mismo trabajo
            doc_id, version = existing.doc_id, existing.version
            supersedes = existing.supersedes
            inherited = classification_of(self.d.metadata.read(ws, doc_id))
        elif replaces:
            previous = self.d.documents.get(replaces)
            if previous is None or previous.workspace_id != ws:
                return await self._reject(state, base, f"No existe {replaces} en el workspace.")
            doc_id, version = replaces, previous.current_version + 1
            supersedes = previous.current_version
            inherited = classification_of(self.d.metadata.read(ws, replaces))
        else:
            doc_id = job.doc_id or self.d.documents.allocate_doc_id()
            version = 1
        if job.doc_id != doc_id:
            self.d.jobs.update(job.assign_document(doc_id))
        await self._note(
            state,
            f"Registrado como {doc_id} v{version} ({detected.format.value})",
            {"doc_id": doc_id, "version": version, "sha256": sha, "format": detected.format},
        )
        return base | {
            "outcome": "continue",
            "doc_id": doc_id,
            "version": version,
            "supersedes": supersedes,
            "classification": state.get("requested_classification")
            or inherited
            or self.d.config.default_classification.value,
        }

    async def _reject(
        self, state: IngestionState, base: dict[str, Any], reason: str
    ) -> dict[str, Any]:
        await self._advance(
            state["job_id"], JobState.REJECTED, reason, {"reason": reason}, error=reason
        )
        self.d.corpus.discard_staging(state["workspace_id"], state["job_id"])
        return base | {"outcome": "end", "errors": [reason]}

    # -------------------------------------------------------------- load_edit (F2-E4)

    async def load_edit(self, state: IngestionState) -> dict[str, Any]:
        """Entrada de una edición manual: reemplaza a ``register`` + ``convert`` + ``normalize``.
        El original es el mismo (copia en staging); el texto es el cuerpo editado en la bóveda."""
        ws, doc_id = state["workspace_id"], str(state.get("replaces_doc_id"))
        meta = self.d.metadata.read(ws, doc_id)
        if meta is None or meta.get("publication", {}).get("status") != "published":
            return await self._reject(state, {}, f"{doc_id} no está publicado: no hay qué editar.")
        version = int(meta["version"]["number"])
        edited = self.d.corpus.read_body(meta["content"]["file"])
        if not edited.endswith("\n"):
            edited += "\n"
        previous = self.d.corpus.read_snapshot(ws, doc_id, version)
        starts = meta["content"].get("page_starts")
        notes: list[str] = []
        if previous is None:
            notes.append("sin instantánea de la versión publicada: páginas sin reubicar ni diff")
            new_starts = starts
            diff = ""
        else:
            new_starts = remap_offsets(previous, edited, starts) if starts else None
            diff = unified_diff(previous, edited, f"{doc_id}.md")
        source = meta["source"]
        ingestion = meta["ingestion"]
        sha = self.d.corpus.sha256(state["staging_path"])
        if sha != source["sha256"]:
            return await self._reject(state, {}, "La copia del original no conserva su SHA-256.")
        edit = {
            "edited_by": "human",
            "previous_version": version,
            "previous_body_sha256": meta["content"]["sha256"],
            "body_sha256": body_sha256(edited),
            "notes": notes,
        }
        edit["report"] = self.d.corpus.write_report(
            ws, doc_id, f"{state['job_id']}.edit", {**edit, "diff": diff}
        )
        md_path = self._staging(state, "canonical.md", edited.encode("utf-8"))
        await self._advance(
            state["job_id"],
            JobState.EXTRACTED,
            f"Edición manual de {doc_id} v{version} leída de la bóveda",
            {"doc_id": doc_id, "previous_version": version, "diff_lines": diff.count("\n")},
        )
        await self._advance(
            state["job_id"],
            JobState.NORMALIZED,
            f"Edición preparada como {doc_id} v{version + 1}",
            {"page_starts_remapped": previous is not None and bool(starts)},
        )
        return {
            "outcome": "continue",
            "sha256": source["sha256"],
            "size_bytes": source["size_bytes"],
            "detected_format": source["format"],
            "mime": source["mime"],
            "doc_id": doc_id,
            "version": version + 1,
            "supersedes": version,
            "classification": classification_of(meta) or self.d.config.default_classification.value,
            "conversion": {
                "tool": ingestion.get("tool", "docling-serve"),
                "status": ingestion["docling_status"],
                "endpoint": ingestion["endpoint"],
                "task_id": ingestion.get("task_id"),
                "server_version": ingestion.get("server_version"),
                "processing_time_s": ingestion.get("processing_time_s"),
                "submitted_at": ingestion["submitted_at"],
                "converted_at": ingestion["converted_at"],
                "errors": ingestion.get("docling_errors", []),
                "options": ingestion["options"],
            },
            "docling_json_path": ingestion.get("artifact"),
            "markdown_path": md_path,
            "page_starts": new_starts,
            "normalization_ops": [*meta["content"].get("normalization", []), "manual_edit"],
            "title": meta["title"],
            "language": {
                "code": meta["content"]["language"],
                "method": meta["content"]["language_method"],
                "score": meta["content"].get("language_score"),
            },
            "edit": edit,
        }

    # -------------------------------------------------------------- convert

    async def convert(self, state: IngestionState) -> dict[str, Any]:
        """Los errores transitorios se relanzan para la ``RetryPolicy``; el resto → ``FAILED``."""
        path = self.d.corpus.resolve(state["staging_path"])
        options = self.d.config.conversion
        try:
            result = await self.d.converter.convert(
                path, source_format=self._format(state), options=options
            )
        except ConversionError as exc:
            telemetry.emit(
                "docling.convert",
                status="timeout" if "timeout" in str(exc).lower() else "infra_error",
                component="docling.serve",
                error_type=type(exc).__name__,
                error_code="DOCLING_TIMEOUT"
                if "timeout" in str(exc).lower()
                else ("DOCLING_UNAVAILABLE" if exc.transient else "DOCLING_FAILED"),
                transient=exc.transient,
            )
            if exc.transient:
                raise
            await self._advance(
                state["job_id"], JobState.FAILED, f"Conversión fallida: {exc}", error=str(exc)
            )
            return {"outcome": "end", "errors": [str(exc)]}
        native = result.tool != "docling-serve"
        telemetry.emit(
            "native.convert" if native else "docling.convert",
            duration_ms=(result.converted_at - result.submitted_at).total_seconds() * 1000,
            component=f"{result.tool}.convert" if native else "docling.serve",
            doc_id=state.get("doc_id"),
            endpoint=result.endpoint,
            task_id=result.task_id,
            docling_status=result.status,
            processing_time_s=result.processing_time_s,
            submitted_at=result.submitted_at.isoformat(),
            converted_at=result.converted_at.isoformat(),
            errors=len(result.errors),
        )
        raw_md = self._staging(state, "raw.md", result.markdown.encode("utf-8"))
        json_path = (
            self._staging(state, "docling.json", dumps(result.docling_json))
            if result.docling_json is not None
            else None
        )
        conversion = {
            "tool": result.tool,
            "status": result.status,
            "endpoint": result.endpoint,
            "task_id": result.task_id,
            "server_version": result.server_version,
            "processing_time_s": result.processing_time_s,
            "submitted_at": result.submitted_at.isoformat(),
            "converted_at": result.converted_at.isoformat(),
            "errors": list(result.errors),
            "options": plain(options),
        }
        await self._advance(
            state["job_id"],
            JobState.EXTRACTED,
            f"Convertido {'sin Docling' if native else 'por Docling'} ({result.status})",
            {
                "processing_time_s": result.processing_time_s,
                "status": result.status,
                "tool": result.tool,
            },
        )
        return {
            "outcome": "continue",
            "conversion": conversion,
            "raw_markdown_path": raw_md,
            "docling_json_path": json_path,
        }

    # -------------------------------------------------------------- normalize

    async def normalize(self, state: IngestionState) -> dict[str, Any]:
        raw = self.d.corpus.read_text(state["raw_markdown_path"])
        normalized = normalize_markdown(raw)
        text, page_map = split_page_markers(normalized.text)
        ops = list(normalized.operations)
        if page_map is not None:
            ops.append("strip_page_break_markers")
        # Solo los formatos paginados conservan el mapa (en XLSX/PPTX los marcadores salen
        # corridos, ADR-017).
        paginated = self._format(state) in PAGINATED
        starts = list(page_map.starts) if page_map and paginated else None
        if starts is None and paginated and self._single_page(state):
            starts = [0]  # una sola página: Docling no inserta marcadores
        title = extract_title(text, state["original_name"])
        language = detect_language(text)
        md_path = self._staging(state, "canonical.md", text.encode("utf-8"))
        await self._advance(
            state["job_id"],
            JobState.NORMALIZED,
            f"Markdown normalizado: «{title}»",
            {"operations": ops, "language": language.code},
        )
        return {
            "markdown_path": md_path,
            "page_starts": starts,
            "normalization_ops": ops,
            "title": title,
            "language": plain(language),
        }

    def _single_page(self, state: IngestionState) -> bool:
        path = state.get("docling_json_path")
        if not path:
            return False
        pages = json.loads(self.d.corpus.read_text(path)).get("pages") or {}
        return len(pages) == 1

    # -------------------------------------------------------------- extract_reference

    async def extract_reference(self, state: IngestionState) -> dict[str, Any]:
        path = self.d.corpus.resolve(state["staging_path"])
        fmt = self._format(state)
        summary: dict[str, Any] = {"available": False, "tool": None, "note": ""}
        if self.d.reference.supports(fmt):
            try:
                reference = await asyncio.to_thread(self.d.reference.extract, path, fmt)
            except Exception as exc:  # una referencia rota no detiene la ingesta
                summary["note"] = f"extractor falló: {exc}"
                reference = None
            if reference is not None:
                ref_path = self._staging(
                    state, "reference.json", dumps(reference_to_dict(reference))
                )
                summary = {
                    "available": True,
                    "tool": reference.tool,
                    "note": reference.note,
                    "units": len(reference.units),
                    "path": ref_path,
                }
        else:
            summary["note"] = f"sin extractor independiente para {fmt.value}"
        await self._note(state, "Referencia independiente extraída", summary)
        return {"reference": summary}

    # -------------------------------------------------------------- validate

    async def validate(self, state: IngestionState) -> dict[str, Any]:
        markdown = self.d.corpus.read_text(state["markdown_path"])
        conversion = state["conversion"]
        structural = structural_checks(
            markdown, docling_status=conversion["status"], docling_errors=conversion["errors"]
        )
        ref_info = state["reference"]
        reference = (
            reference_from_dict(json.loads(self.d.corpus.read_text(ref_info["path"])))
            if ref_info.get("available")
            else None
        )
        fidelity = assess_fidelity(
            markdown,
            reference,
            thresholds=self.d.config.fidelity,
            check_numbers=self._format(state) is not SourceFormat.XLSX,
        )
        mandatory: list[str] = []
        if not self.d.corpus.exists(state["staging_path"]):
            mandatory.append("source_missing: el original no está en staging")
        elif self.d.corpus.sha256(state["staging_path"]) != state["sha256"]:
            mandatory.append("source_hash: el original cambió durante la ingesta")
        outcome = self.d.config.publication_policy.decide(
            structural,
            fidelity,
            docling_status=conversion["status"],
            docling_errors=conversion["errors"],
            mandatory_errors=mandatory,
        )
        report = {
            "job_id": state["job_id"],
            "doc_id": state["doc_id"],
            "version": state["version"],
            "validated_at": self.d.clock.now(),
            "structural": structural,
            "fidelity": fidelity,
            "reference": ref_info,
            "decision": outcome.decision,
            "validation_status": outcome.validation_status,
            "verification": outcome.verification,
            "reasons": outcome.reasons,
            "policy": self.d.config.publication_policy.mode,
        }
        report_path = self.d.corpus.write_report(
            state["workspace_id"], state["doc_id"], state["job_id"], plain(report)
        )
        data = {
            "decision": outcome.decision,
            "token_coverage": fidelity.token_coverage,
            "numeric_coverage": fidelity.numeric_coverage,
            "low_coverage_units": fidelity.low_coverage_units,
            "reasons": outcome.reasons,
        }
        if outcome.decision is ValidationDecision.PASS:
            await self._advance(state["job_id"], JobState.VALIDATED, "Validación superada", data)
        elif outcome.decision is ValidationDecision.REVIEW:
            await self._advance(
                state["job_id"], JobState.NEEDS_REVIEW, "Requiere revisión humana", data
            )
        else:
            await self._note(state, "Validación fallida: a cuarentena", data)
        return {
            "structural": plain(structural),
            "fidelity": plain(fidelity),
            "decision": outcome.decision.value,
            "validation_status": outcome.validation_status.value,
            "verification": outcome.verification.value,
            "reasons": list(outcome.reasons),
            "report_path": report_path,
            "warnings": list(structural.warnings),
        }

    # -------------------------------------------------------------- review_gate

    async def review_gate(self, state: IngestionState) -> dict[str, Any]:
        # Sin efectos secundarios antes de interrupt(): este nodo se reejecuta al reanudar.
        answer = interrupt(
            {
                "job_id": state["job_id"],
                "doc_id": state["doc_id"],
                "title": state["title"],
                "reasons": state.get("reasons", []),
                "low_coverage_units": state.get("fidelity", {}).get("low_coverage_units", []),
                "report_path": state.get("report_path"),
                "markdown_path": state["markdown_path"],
            }
        )
        decision = ReviewDecision(answer["decision"])
        review = {
            "reviewer": str(answer.get("reviewer") or "anónimo"),
            "decision": decision.value,
            "notes": str(answer.get("notes") or ""),
            "at": self.d.clock.now().isoformat(),
        }
        if decision is ReviewDecision.APPROVE:
            await self._advance(
                state["job_id"], JobState.VALIDATED, f"Aprobado por {review['reviewer']}", review
            )
            return {"review": review, "decision": ValidationDecision.PASS.value}
        await self._note(state, f"Rechazado por {review['reviewer']}", review)
        return {"review": review, "decision": ValidationDecision.QUARANTINE.value}

    # -------------------------------------------------------------- quarantine

    async def quarantine(self, state: IngestionState) -> dict[str, Any]:
        ws, doc_id, sha = state["workspace_id"], state["doc_id"], state["sha256"]
        reasons = state.get("commit_errors") or state.get("reasons") or ["sin detalle"]
        report = {
            "job_id": state["job_id"],
            "doc_id": doc_id,
            "original_name": state["original_name"],
            "sha256": sha,
            "reasons": reasons,
            "review": state.get("review"),
            "validation_report": state.get("report_path"),
            "publication": {"status": PublicationStatus.QUARANTINED.value},
        }
        folder = self.d.corpus.quarantine(ws, doc_id, sha[:12], state["staging_path"], report)
        if state.get("version", 1) == 1 and self.d.documents.get(doc_id) is None:
            self.d.documents.save(
                Document(
                    doc_id,
                    ws,
                    state.get("title", state["original_name"]),
                    1,
                    PublicationStatus.QUARANTINED,
                )
            )
        self.d.corpus.discard_staging(ws, state["job_id"])
        await self._advance(
            state["job_id"],
            JobState.QUARANTINED,
            "Documento en cuarentena",
            {"folder": folder, "reasons": reasons},
            error="; ".join(reasons),
        )
        return {"outcome": "end"}

    # -------------------------------------------------------------- commit_corpus

    async def commit_corpus(self, state: IngestionState) -> dict[str, Any]:
        ws, doc_id, version, sha = (
            state["workspace_id"],
            state["doc_id"],
            state["version"],
            state["sha256"],
        )
        source_path = self.d.corpus.commit_source(
            ws, doc_id, state["staging_path"], state["original_name"], sha[:12]
        )
        markdown = self.d.corpus.read_text(state["markdown_path"])
        content_path = self.d.corpus.write_markdown(ws, doc_id, markdown)
        artifact_path = None
        if state.get("docling_json_path"):
            artifact = json.loads(self.d.corpus.read_text(str(state["docling_json_path"])))
            artifact_path = self.d.corpus.write_artifact(ws, doc_id, sha[:12], artifact)
        stats = markdown_stats(markdown)
        meta = build_metadata(
            state,
            source_path=source_path,
            content_path=content_path,
            content_sha256=self.d.corpus.body_sha256(content_path),
            content_chars=stats["chars"],
            content_words=stats["words"],
            artifact_path=artifact_path,
            validated_at=self.d.clock.now().isoformat(),
            publication=PublicationStatus.APPROVED,
        )
        # Revalidar contra los archivos reales (§11.3): esquema + hashes.
        errors = schema_errors(meta)
        if self.d.corpus.sha256(source_path) != sha:
            errors.append("el original copiado no conserva su SHA-256")
        if errors:
            await self._note(state, "Metadatos inválidos", {"errors": errors})
            return {"commit_errors": errors}
        metadata_path = self.d.metadata.write(ws, doc_id, meta)
        previous = self.d.documents.get(doc_id)
        status = previous.publication_status if previous else PublicationStatus.APPROVED
        self.d.documents.save(Document(doc_id, ws, state["title"], version, status))
        record = DocumentVersion(
            doc_id=doc_id,
            version=version,
            source_sha256=sha,
            original_name=state["original_name"],
            format=self._format(state),
            size_bytes=state["size_bytes"],
            paths=DocumentPaths(source_path, content_path, artifact_path, metadata_path),
            validation_status=ValidationStatus(state["validation_status"]),
            supersedes=state.get("supersedes"),
        )
        if self.d.documents.get_version(doc_id, version) is None:
            self.d.documents.add_version(record)
        else:
            self.d.documents.update_version(record)
        await self._note(state, "Corpus actualizado", {"metadata": metadata_path})
        return {
            "commit_errors": [],
            "source_path": source_path,
            "content_path": content_path,
            "artifact_path": artifact_path,
            "metadata_path": metadata_path,
        }

    # -------------------------------------------------------------- chunk

    async def chunk(self, state: IngestionState) -> dict[str, Any]:
        markdown = self.d.corpus.read_body(state["content_path"])
        artifact_path = state.get("artifact_path")
        artifact = self.d.corpus.read_artifact(artifact_path) if artifact_path else None
        starts = state.get("page_starts")
        page_map = PageMap(tuple(starts)) if starts else None
        provenance = build_provenance(artifact, self._format(state), page_map)
        chunks = chunk_markdown(
            markdown,
            doc_id=state["doc_id"],
            version=state["version"],
            source_sha256=state["sha256"],
            provenance=provenance,
            max_chars=self.d.config.chunk_max_chars,
        )
        path = self._staging(state, "chunks.json", dumps([chunk_to_dict(c) for c in chunks]))
        await self._advance(
            state["job_id"], JobState.CHUNKED, f"{len(chunks)} fragmentos", {"chunks": len(chunks)}
        )
        return {"chunks_path": path, "chunks_count": len(chunks)}

    # -------------------------------------------------------------- index

    async def index(self, state: IngestionState) -> dict[str, Any]:
        raw = json.loads(self.d.corpus.read_text(state["chunks_path"]))
        chunks = [chunk_from_dict(item) for item in raw]
        document = IndexedDocument(
            doc_id=state["doc_id"],
            workspace_id=state["workspace_id"],
            title=state["title"],
            version=state["version"],
            source_format=self._format(state),
            verification=Verification(state["verification"]),
            published_at=self.d.clock.now(),
            chunk_count=len(chunks),
            classification=Classification(state["classification"]),
            original_name=state["original_name"],
        )
        with telemetry.span(
            "index.publish",
            component="index.fts5",
            doc_id=state["doc_id"],
            version=state["version"],
            chunks=len(chunks),
            replaced_version=state.get("supersedes"),
        ):
            await asyncio.to_thread(self.d.index.publish, document, chunks)  # atómico (ADR-012)
        relations = self._relations(state, chunks)
        self.d.relations.replace_for(state["workspace_id"], state["doc_id"], relations)
        await self._advance(
            state["job_id"],
            JobState.INDEXED,
            "Indexado (BM25)",
            {"chunks": len(chunks), "relations": [f"{r.kind}:{r.dst_doc}" for r in relations]},
        )
        return {}

    def _relations(self, state: IngestionState, chunks: list[Chunk]) -> list[Relation]:
        return document_relations(
            self.d.index,
            state["workspace_id"],
            state["doc_id"],
            state["title"],
            self.d.corpus.read_body(state["content_path"]),
            (h for c in chunks for h in c.heading_path),
        )

    # -------------------------------------------------------------- publish

    async def publish(self, state: IngestionState) -> dict[str, Any]:
        ws, doc_id, version = state["workspace_id"], state["doc_id"], state["version"]
        now = self.d.clock.now()
        meta = self.d.metadata.read(ws, doc_id)
        if meta is None:
            raise DomainError(f"metadatos ausentes para {doc_id}")
        meta["chunking"] = {
            "strategy": STRATEGY,
            "max_chars": self.d.config.chunk_max_chars,
            "chunk_count": state["chunks_count"],
            "chunked_at": now.isoformat(),
        }
        meta["publication"] |= {
            "status": PublicationStatus.PUBLISHED.value,
            "published_at": now.isoformat(),
        }
        self.d.metadata.write(ws, doc_id, meta)
        self.d.documents.save(
            Document(doc_id, ws, state["title"], version, PublicationStatus.PUBLISHED)
        )
        # Instantánea del cuerpo publicado: base para comparar una edición manual (F2-E4).
        self.d.corpus.write_snapshot(
            ws, doc_id, version, self.d.corpus.read_body(meta["content"]["file"])
        )
        record = self.d.documents.get_version(doc_id, version)
        if record is not None:
            self.d.documents.update_version(replace(record, published_at=now))
        try:  # la bóveda Obsidian es una vista: si falla, la publicación sigue siendo válida
            vault = refresh_vault(ws, self.d.corpus, self.d.metadata, self.d.relations)
            if vault.skipped or vault.restored or vault.warnings:
                await self._note(
                    state,
                    "Bóveda Obsidian con advertencias",
                    {
                        "skipped": list(vault.skipped),
                        "restored": list(vault.restored),
                        "warnings": list(vault.warnings),
                    },
                )
        except Exception as exc:
            await self._note(state, "Bóveda Obsidian no actualizada", {"error": str(exc)})
        self.d.corpus.discard_staging(ws, state["job_id"])
        await self._advance(
            state["job_id"],
            JobState.PUBLISHED,
            f"Publicado: «{state['title']}»",
            {
                "doc_id": doc_id,
                "version": version,
                "chunks": state["chunks_count"],
                "verification": state["verification"],
            },
        )
        return {"outcome": "end"}
