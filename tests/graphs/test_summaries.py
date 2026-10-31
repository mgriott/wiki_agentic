"""Generación de resúmenes (ADR-030) con un LLM guionado: map-reduce, citas validadas, artefacto,
pendientes, reindex sin LLM e interrupción."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from tests.fakes.llm import ScriptedChatModel
from tests.fakes.stores import (
    InMemoryCorpusStore,
    InMemoryMetadataStore,
    InMemorySearchIndex,
    InMemorySummaryIndex,
)
from tests.fakes.system import FakeClock
from wiki_agentica.application.ports.search import IndexedDocument, SearchQuery
from wiki_agentica.application.use_cases.summaries import (
    SummaryConfig,
    SummaryError,
    SummaryInterruptedError,
    index_stored_summaries,
    pending_summaries,
    summarize_document,
)
from wiki_agentica.domain.models import Chunk, Locator
from wiki_agentica.domain.states import LocatorKind, SourceFormat, Verification

WS = "default"
DOC = "DOC-000003"
NOW = datetime(2026, 10, 28, tzinfo=UTC)
FILLER = " ".join(["explica"] * 70)


def _answer(messages: list[BaseMessage]) -> AIMessage:
    """Resume citando los ids cortos que aparecen en el prompt (como haría un buen modelo)."""
    prompt = str(messages[-1].content)
    ids = list(dict.fromkeys(re.findall(r"\[(c\d{4})\]", prompt)))
    return AIMessage(f"Las almas bajo el altar son Israel [{ids[0]}]. {FILLER} [{ids[-1]}].")


def _bad(_messages: list[BaseMessage]) -> AIMessage:
    return AIMessage("Resumen sin ninguna cita.")


@pytest.fixture
def env() -> dict[str, Any]:
    index, metadata, corpus = InMemorySearchIndex(), InMemoryMetadataStore(), InMemoryCorpusStore()
    chunks = [
        Chunk(
            DOC,
            1,
            n,
            f"s{n // 2 + 1:04d}",
            ("El Quinto Sello",),
            f"Párrafo {n}. " + "texto " * 300,
            0,
            10,
            Locator(LocatorKind.SECTION),
            "a" * 64,
        )
        for n in range(4)
    ]
    index.publish(
        IndexedDocument(
            DOC, WS, "El Quinto Sello", 1, SourceFormat.PDF, Verification.VERIFIED, NOW, 4
        ),
        chunks,
    )
    path = corpus.write_markdown(WS, DOC, "cuerpo\n")
    metadata.write(
        WS,
        DOC,
        {
            "id": DOC,
            "title": "El Quinto Sello",
            "version": {"number": 1},
            "content": {"file": path, "sha256": "b" * 64, "language": "es"},
            "publication": {"status": "published"},
        },
    )
    return {
        "index": index,
        "metadata": metadata,
        "corpus": corpus,
        "summaries": InMemorySummaryIndex(),
    }


async def _run(env: dict[str, Any], model: ScriptedChatModel, **kwargs: Any) -> Any:
    return await summarize_document(
        WS,
        DOC,
        metadata=env["metadata"],
        corpus=env["corpus"],
        index=env["index"],
        summaries=env["summaries"],
        model=model,
        clock=FakeClock(),
        config=SummaryConfig("fake-8b", max_chars_per_passage=4000),
        **kwargs,
    )


async def test_map_reduce_writes_artifact_and_indexes(env: dict[str, Any]) -> None:
    assert pending_summaries(WS, env["metadata"], env["corpus"]) == [DOC]
    model = ScriptedChatModel(script=[_answer, _answer, _answer])  # 2 pasajes + documento
    progress: list[str] = []
    data = await _run(env, model, progress=progress.append)
    assert [p.group_id for p in data.passages] == ["g001", "g002"]
    assert data.passages[0].cited == (f"{DOC}@v1#c0000", f"{DOC}@v1#c0001")
    assert data.document is not None and data.document.group_id == "doc"
    assert "2 pasajes" in progress[0]
    stored = env["corpus"].read_summaries(WS, DOC, 1)
    assert stored["generated"] is True and stored["model"] == "fake-8b"
    assert pending_summaries(WS, env["metadata"], env["corpus"]) == []
    hits = env["summaries"].search_summaries(SearchQuery(WS, "almas Israel", top_k=5))
    assert hits and {h.level for h in hits} == {"document", "passage"}


async def test_invalid_passage_is_retried_then_skipped(env: dict[str, Any]) -> None:
    model = ScriptedChatModel(script=[_bad, _bad, _answer, _answer])
    data = await _run(env, model)
    assert data.skipped == ("g001",)
    assert [p.group_id for p in data.passages] == ["g002"]


async def test_nothing_valid_leaves_document_pending(env: dict[str, Any]) -> None:
    model = ScriptedChatModel(script=[_bad] * 4)
    with pytest.raises(SummaryError):
        await _run(env, model)
    assert env["corpus"].read_summaries(WS, DOC, 1) is None
    assert pending_summaries(WS, env["metadata"], env["corpus"]) == [DOC]


async def test_stale_when_body_changes_and_reindex_reuses_artifact(env: dict[str, Any]) -> None:
    await _run(env, ScriptedChatModel(script=[_answer] * 3))
    env["summaries"].remove_summaries(WS, DOC)  # como hace publish() al reindexar
    assert index_stored_summaries(WS, env["metadata"], env["corpus"], env["summaries"]) == 1
    assert len(env["summaries"].document_summaries(WS, DOC)) == 3  # sin LLM
    meta = env["metadata"].read(WS, DOC)
    meta["content"]["sha256"] = "c" * 64  # edición manual del cuerpo
    env["metadata"].write(WS, DOC, meta)
    assert pending_summaries(WS, env["metadata"], env["corpus"]) == [DOC]
    assert index_stored_summaries(WS, env["metadata"], env["corpus"], env["summaries"]) == 0


async def test_interrupted_between_passages(env: dict[str, Any]) -> None:
    calls = iter([False, True])
    with pytest.raises(SummaryInterruptedError):
        await _run(env, ScriptedChatModel(script=[_answer] * 3), should_stop=lambda: next(calls))
    assert env["corpus"].read_summaries(WS, DOC, 1) is None


async def test_crash_keeps_progress_and_resume_continues(env: dict[str, Any]) -> None:
    """Un corte (memoria, apagado) no pierde los pasajes hechos: se retoma desde el siguiente."""

    def crash(_messages: list[BaseMessage]) -> AIMessage:
        raise MemoryError("sin memoria")

    # g001 sale bien; g002 y el documento revientan (2 intentos c/u) → sin artefacto final
    with pytest.raises(SummaryError):
        await _run(env, ScriptedChatModel(script=[_answer, crash, crash, crash, crash]))
    assert env["corpus"].read_summaries(WS, DOC, 1) is None
    partial = env["corpus"].read_summaries(WS, DOC, 1, partial=True)
    assert [p["group_id"] for p in partial["passages"]] == ["g001"]

    model = ScriptedChatModel(script=[_answer, _answer])  # solo g002 + documento
    progress: list[str] = []
    data = await _run(env, model, progress=progress.append)
    assert [p.group_id for p in data.passages] == ["g001", "g002"]
    assert any("retomando: 1 pasajes" in line for line in progress)
    assert any("faltan ~" in line for line in progress)
    assert model.script == []  # no repitió g001
    assert env["corpus"].read_summaries(WS, DOC, 1, partial=True) is None  # avance limpio


def test_reduce_input_is_bounded() -> None:
    from wiki_agentica.application.use_cases.summaries import reduce_input
    from wiki_agentica.domain.summaries import PassageSummary

    passages = [
        PassageSummary(f"g{n:03d}", (), ("S",), " ".join(["palabra"] * 200) + " [c0001]", ())
        for n in range(17)
    ]
    body = reduce_input(passages, 1800)
    assert len(body.split()) < 1800 + 17 * 3  # + encabezado y "…" de cada pasaje
    assert body.count("(S)") == 17  # ningún pasaje queda fuera
    short = reduce_input(passages[:2], 1800)
    assert "…" not in short  # si cabe, no se recorta
