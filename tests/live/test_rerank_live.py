"""Cross-encoder ONNX real (ADR-028). Se omite sin el extra ``rerank`` o sin el modelo en caché:
las pruebas nunca descargan nada. Para tenerlo en caché: ``WIKI_RERANK=onnx uv run wiki doctor``."""

from __future__ import annotations

import pytest

from wiki_agentica.adapters.outbound.rerank.onnx_cross_encoder import (
    DEFAULT_MODEL,
    DEFAULT_ONNX_FILE,
    OnnxCrossEncoder,
)
from wiki_agentica.application.ports import Reranker

pytestmark = pytest.mark.rerank_live


@pytest.fixture(scope="module")
def reranker() -> OnnxCrossEncoder:
    hub = pytest.importorskip("huggingface_hub")
    pytest.importorskip("onnxruntime")
    for name in (DEFAULT_ONNX_FILE, "tokenizer.json"):
        if not isinstance(hub.try_to_load_from_cache(DEFAULT_MODEL, name), str):
            pytest.skip(f"{DEFAULT_MODEL}/{name} no está en el caché")
    return OnnxCrossEncoder()


def test_satisfies_port(reranker: OnnxCrossEncoder) -> None:
    assert isinstance(reranker, Reranker)
    assert reranker.score("x", []) == []


def test_relevant_passage_scores_higher_in_spanish_and_english(reranker: OnnxCrossEncoder) -> None:
    es = reranker.score(
        "¿cuál fue el margen operativo?",
        [
            "Las rutas de transporte cambiaron en marzo.",
            "El margen operativo fue del 18 por ciento.",
        ],
    )
    assert es[1] > es[0]
    en = reranker.score(
        "who founded the city?",
        ["The city was founded by Andrew Ryan in 1946.", "Prices rose sharply last year."],
    )
    assert en[0] > en[1]


def test_long_passages_are_truncated_not_rejected(reranker: OnnxCrossEncoder) -> None:
    (score,) = reranker.score("margen operativo", ["margen operativo " * 2000])
    assert isinstance(score, float)
