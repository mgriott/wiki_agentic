"""Embedder del servidor de modelos (Ollama /api/embed) con un transporte falso."""

from __future__ import annotations

import json

import httpx
import pytest

from wiki_agentica.adapters.outbound.embeddings.ollama_embedder import (
    OllamaEmbedder,
    OllamaEmbedderError,
)
from wiki_agentica.application.ports import Embedder


def _embedder(handler: httpx.MockTransport) -> OllamaEmbedder:
    return OllamaEmbedder("http://servidor:11434/v1", dim=3, transport=handler)


def test_prefixes_normalizes_and_strips_the_v1_suffix() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        inputs = json.loads(request.content)["input"]
        return httpx.Response(200, json={"embeddings": [[3.0, 4.0, 0.0] for _ in inputs]})

    embedder = _embedder(httpx.MockTransport(handler))
    assert isinstance(embedder, Embedder)
    (query,) = embedder.embed_queries(["¿qué es?"])
    (passage,) = embedder.embed_passages(["texto"])
    assert query == pytest.approx([0.6, 0.8, 0.0])
    assert passage == pytest.approx([0.6, 0.8, 0.0])
    assert str(seen[0].url) == "http://servidor:11434/api/embed"
    assert json.loads(seen[0].content)["input"] == ["search_query: ¿qué es?"]
    assert json.loads(seen[1].content)["input"] == ["search_document: texto"]
    assert embedder.name == "ollama:nomic-embed-text"


def test_sends_big_inputs_in_batches_and_keeps_the_order() -> None:
    sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        inputs = json.loads(request.content)["input"]
        sizes.append(len(inputs))
        return httpx.Response(200, json={"embeddings": [[float(len(t)), 1.0, 0.0] for t in inputs]})

    texts = ["x" * n for n in range(1, 71)]
    vectors = _embedder(httpx.MockTransport(handler)).embed_passages(texts)
    assert sizes == [32, 32, 6]
    assert len(vectors) == 70
    assert vectors[0][0] < vectors[-1][0]  # a más largo, mayor componente tras normalizar


def test_failures_are_reported_as_embedder_errors() -> None:
    down = httpx.MockTransport(lambda request: httpx.Response(500))
    with pytest.raises(OllamaEmbedderError):
        _embedder(down).embed_queries(["a"])
    short = httpx.MockTransport(lambda request: httpx.Response(200, json={"embeddings": []}))
    with pytest.raises(OllamaEmbedderError, match="0 vectores"):
        _embedder(short).embed_queries(["a"])
    assert _embedder(down).embed_queries([]) == []
