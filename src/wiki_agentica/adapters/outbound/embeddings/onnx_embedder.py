"""Embeddings ONNX en CPU para la búsqueda semántica (ADR-031): ``onnxruntime`` + ``tokenizers``.

Modelo por defecto: ``multilingual-e5-small`` (384 dimensiones, español incluido). Requiere los
prefijos ``query: `` y ``passage: ``. El modelo se descarga del Hub de Hugging Face al caché
estándar en el primer uso; requiere el extra ``rerank`` (mismas librerías que el cross-encoder).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any

DEFAULT_MODEL = "Xenova/multilingual-e5-small"
# int8 sin instrucciones AVX-512: el ONNX cuantizado del repositorio oficial las exige
DEFAULT_ONNX_FILE = "onnx/model_quantized.onnx"
DEFAULT_DIM = 384
_BATCH = 16


class EmbedderUnavailableError(RuntimeError):
    pass


class OnnxEmbedder:
    """Implementa ``Embedder``. Carga diferida y segura entre hilos (el chat corre en paralelo)."""

    def __init__(
        self,
        model_id: str = DEFAULT_MODEL,
        onnx_file: str = DEFAULT_ONNX_FILE,
        *,
        max_length: int = 512,
        dim: int = DEFAULT_DIM,
    ) -> None:
        self.model_id = model_id
        self.onnx_file = onnx_file
        self.max_length = max_length
        self.dim = dim
        self.name = f"{model_id}:{onnx_file.rsplit('/', 1)[-1]}"
        self._lock = threading.Lock()
        self._session: Any = None
        self._tokenizer: Any = None
        self._inputs: set[str] = set()

    def _load(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            try:
                import onnxruntime as ort
                from tokenizers import Tokenizer
            except ImportError as exc:
                raise EmbedderUnavailableError(
                    "falta el extra de búsqueda semántica: uv sync --all-groups --extra rerank"
                ) from exc
            model_path = self._fetch(self.onnx_file)
            tokenizer = Tokenizer.from_file(self._fetch("tokenizer.json"))
            tokenizer.enable_truncation(self.max_length)
            pad_id = tokenizer.token_to_id("<pad>")
            tokenizer.enable_padding(pad_id=pad_id if pad_id is not None else 0)
            self._tokenizer = tokenizer
            self._session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
            self._inputs = {i.name for i in self._session.get_inputs()}

    def _fetch(self, filename: str) -> str:
        """Ruta local del archivo: el caché primero (sin red); si falta, se descarga una vez."""
        from huggingface_hub import hf_hub_download, try_to_load_from_cache

        cached = try_to_load_from_cache(self.model_id, filename)
        if isinstance(cached, str):
            return cached
        return hf_hub_download(self.model_id, filename)

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed([f"query: {t}" for t in texts])

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed([f"passage: {t}" for t in texts])

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        self._load()
        import numpy as np

        vectors: list[list[float]] = []
        for start in range(0, len(texts), _BATCH):
            encoded = self._tokenizer.encode_batch(list(texts[start : start + _BATCH]))
            mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
            feed = {
                "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
                "attention_mask": mask,
            }
            if "token_type_ids" in self._inputs:  # XLM-R no lo usa
                feed["token_type_ids"] = np.zeros_like(feed["input_ids"])
            hidden = self._session.run(None, feed)[0]  # (lote, tokens, dim)
            weights = mask[:, :, None].astype(hidden.dtype)
            pooled = (hidden * weights).sum(axis=1) / np.maximum(weights.sum(axis=1), 1e-9)
            norms = np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-12)
            vectors.extend((pooled / norms).astype(np.float32).tolist())
        return vectors
