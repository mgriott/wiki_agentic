"""Cross-encoder ONNX en CPU (ADR-028): ``onnxruntime`` + ``tokenizers``, sin PyTorch.

El modelo y el tokenizador se descargan del Hub de Hugging Face al caché estándar en el primer
uso. Requiere el extra ``rerank`` (``uv sync --extra rerank``).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Any

DEFAULT_MODEL = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
DEFAULT_ONNX_FILE = "onnx/model_quint8_avx2.onnx"


class RerankerUnavailableError(RuntimeError):
    pass


class OnnxCrossEncoder:
    """Implementa ``Reranker``. Carga diferida y segura entre hilos (el chat corre en paralelo)."""

    def __init__(
        self,
        model_id: str = DEFAULT_MODEL,
        onnx_file: str = DEFAULT_ONNX_FILE,
        *,
        max_length: int = 256,
    ) -> None:
        self.model_id = model_id
        self.onnx_file = onnx_file
        self.max_length = max_length
        self.name = f"{model_id}:{onnx_file.rsplit('/', 1)[-1]}"
        self._lock = threading.Lock()
        self._session: Any = None
        self._tokenizer: Any = None

    def _load(self) -> None:
        with self._lock:
            if self._session is not None:
                return
            try:
                import onnxruntime as ort
                from tokenizers import Tokenizer
            except ImportError as exc:
                raise RerankerUnavailableError(
                    "falta el extra de rerank: uv sync --all-groups --extra rerank"
                ) from exc
            model_path = self._fetch(self.onnx_file)
            tokenizer = Tokenizer.from_file(self._fetch("tokenizer.json"))
            # solo se trunca el pasaje: la pregunta llega entera
            tokenizer.enable_truncation(self.max_length, strategy="only_second")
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

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        self._load()
        import numpy as np

        encoded = self._tokenizer.encode_batch([(query, p) for p in passages])
        feed = {
            "input_ids": np.array([e.ids for e in encoded], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encoded], dtype=np.int64),
        }
        if "token_type_ids" in self._inputs:  # modelos BERT; XLM-R no lo usa
            feed["token_type_ids"] = np.array([e.type_ids for e in encoded], dtype=np.int64)
        logits = self._session.run(None, feed)[0]
        return [float(row[0]) for row in logits]
