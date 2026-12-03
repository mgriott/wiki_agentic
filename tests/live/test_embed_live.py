"""Embedder ONNX real (ADR-031). Se omite sin el extra ``rerank`` o sin el modelo en caché:
las pruebas nunca descargan nada. Para tenerlo en caché: ``WIKI_SEARCH_MODE=hybrid wiki doctor``."""

from __future__ import annotations

import pytest

from wiki_agentica.adapters.outbound.embeddings.onnx_embedder import (
    DEFAULT_MODEL,
    DEFAULT_ONNX_FILE,
    OnnxEmbedder,
)
from wiki_agentica.application.ports import Embedder

pytestmark = pytest.mark.embed_live


@pytest.fixture(scope="module")
def embedder() -> OnnxEmbedder:
    hub = pytest.importorskip("huggingface_hub")
    pytest.importorskip("onnxruntime")
    for name in (DEFAULT_ONNX_FILE, "tokenizer.json"):
        if not isinstance(hub.try_to_load_from_cache(DEFAULT_MODEL, name), str):
            pytest.skip(f"{DEFAULT_MODEL}/{name} no está en el caché")
    return OnnxEmbedder()


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def test_satisfies_port_and_vectors_are_unit_length(embedder: OnnxEmbedder) -> None:
    assert isinstance(embedder, Embedder)
    assert embedder.embed_passages([]) == []
    (vector,) = embedder.embed_queries(["margen operativo"])
    assert len(vector) == embedder.dim == 384
    assert _dot(vector, vector) == pytest.approx(1.0, abs=1e-4)


def test_paraphrase_is_closer_than_an_unrelated_text(embedder: OnnxEmbedder) -> None:
    (query,) = embedder.embed_queries(["¿cuánta ganancia obtuvo la empresa?"])
    related, unrelated = embedder.embed_passages(
        ["El beneficio de la compañía fue de 40 millones.", "Las rutas de transporte cambiaron."]
    )
    assert _dot(query, related) > _dot(query, unrelated)


def test_long_passages_are_truncated_not_rejected(embedder: OnnxEmbedder) -> None:
    (vector,) = embedder.embed_passages(["margen operativo " * 3000])
    assert len(vector) == 384
