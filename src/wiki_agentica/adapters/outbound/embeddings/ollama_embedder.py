"""Embeddings por el servidor de modelos (Ollama ``/api/embed``), p. ej. ``nomic-embed-text``.

Alternativa al ONNX local (ADR-031): el cálculo ocurre en el servidor remoto, así que cada consulta
depende de la red. ``nomic-embed-text`` exige prefijos de tarea (``search_query:`` y
``search_document:``). Los vectores se normalizan (L2) aquí, sin confiar en el servidor.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import httpx

DEFAULT_MODEL = "nomic-embed-text"
DEFAULT_DIM = 768
_BATCH = 32


class OllamaEmbedderError(RuntimeError):
    pass


class OllamaEmbedder:
    """Implementa ``Embedder``."""

    def __init__(
        self,
        base_url: str,
        model: str = DEFAULT_MODEL,
        *,
        dim: int = DEFAULT_DIM,
        timeout_s: float = 120.0,
        query_prefix: str = "search_query: ",
        passage_prefix: str = "search_document: ",
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/").removesuffix("/v1")
        self.model = model
        self.dim = dim
        self.name = f"ollama:{model}"
        self.timeout_s = timeout_s
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self._transport = transport

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed([f"{self.query_prefix}{t}" for t in texts])

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed([f"{self.passage_prefix}{t}" for t in texts])

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        if not texts:
            return vectors
        with httpx.Client(timeout=self.timeout_s, transport=self._transport) as client:
            for start in range(0, len(texts), _BATCH):
                batch = list(texts[start : start + _BATCH])
                try:
                    response = client.post(
                        f"{self.base_url}/api/embed", json={"model": self.model, "input": batch}
                    )
                    response.raise_for_status()
                    embeddings = response.json()["embeddings"]
                except (httpx.HTTPError, KeyError, ValueError) as exc:
                    raise OllamaEmbedderError(f"{self.name}: {exc!r}") from exc
                if len(embeddings) != len(batch):
                    raise OllamaEmbedderError(
                        f"{self.name}: {len(embeddings)} vectores para {len(batch)} textos"
                    )
                vectors.extend(_normalize(v) for v in embeddings)
        return vectors


def _normalize(vector: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / norm for x in vector]
