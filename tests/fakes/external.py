"""Fakes de servicios externos: conversor, extractor de referencia, detector y LLM."""

from __future__ import annotations

import math
import re
import zlib
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from wiki_agentica.application.ports.conversion import (
    ConversionError,
    ConversionOptions,
    ConversionResult,
)
from wiki_agentica.application.ports.format_detection import DetectedFormat
from wiki_agentica.application.ports.reference import ReferenceText
from wiki_agentica.domain.states import SourceFormat

if TYPE_CHECKING:
    from langchain_core.language_models import BaseChatModel


class FakeConverter:
    """Devuelve un resultado guionado por nombre de archivo, o lanza los errores indicados."""

    def __init__(
        self,
        results: dict[str, ConversionResult] | None = None,
        failures: list[ConversionError] | None = None,
        default: Callable[[Path], ConversionResult] | None = None,
    ) -> None:
        self.results = results or {}
        self.failures = list(failures or [])
        self.default = default
        self.calls: list[Path] = []

    async def convert(
        self, path: Path, *, source_format: SourceFormat, options: ConversionOptions
    ) -> ConversionResult:
        self.calls.append(path)
        if self.failures:
            raise self.failures.pop(0)
        if path.name in self.results:
            return self.results[path.name]
        if self.default is not None:
            return self.default(path)
        raise ConversionError(f"sin resultado guionado para {path.name}", transient=False)


def make_conversion(markdown: str, *, status: str = "success") -> ConversionResult:
    at = datetime(2026, 10, 15, 12, 0, tzinfo=UTC)
    return ConversionResult(
        status=status,  # type: ignore[arg-type]
        markdown=markdown,
        docling_json={"texts": [], "tables": []},
        endpoint="/v1/convert/file/async",
        options=ConversionOptions(),
        submitted_at=at,
        converted_at=at,
        processing_time_s=0.1,
        task_id="task-1",
    )


class FakeReferenceExtractor:
    def __init__(self, references: dict[str, ReferenceText | None] | None = None) -> None:
        self.references = references or {}

    def supports(self, source_format: SourceFormat) -> bool:
        return not source_format.is_image

    def extract(self, path: Path, source_format: SourceFormat) -> ReferenceText | None:
        return self.references.get(path.name)


class FakeFormatDetector:
    """Detecta por extensión: suficiente para pruebas de grafos (el real usa firmas)."""

    def detect(self, path: Path, *, name_hint: str | None = None) -> DetectedFormat | None:
        suffix = Path(name_hint or path.name).suffix.lower().lstrip(".")
        aliases = {"jpg": "jpeg", "tif": "tiff", "markdown": "md", "htm": "html"}
        try:
            fmt = SourceFormat(aliases.get(suffix, suffix))
        except ValueError:
            return None
        return DetectedFormat(fmt, f"application/{fmt.value}", "extension-hint")


class FakeChatModelProvider:
    def __init__(self, model: BaseChatModel | None = None) -> None:
        self._model = model

    @property
    def configured(self) -> bool:
        return self._model is not None

    def get_model(self) -> BaseChatModel | None:
        return self._model


class FakeEmbedder:
    """Bolsa de palabras con hash a 64 dimensiones. ``synonyms`` mapea una palabra a otra para
    simular que el modelo las considera cercanas (lo que BM25 no ve). Puede fallar a pedido."""

    dim = 64

    def __init__(
        self, *, synonyms: dict[str, str] | None = None, fail: bool = False, name: str = "fake-e5"
    ) -> None:
        self.name = name
        self.fail = fail
        self.synonyms = synonyms or {}
        self.calls = 0

    def _vector(self, text: str) -> list[float]:
        counts = [0.0] * self.dim
        for word in re.findall(r"\w{4,}", text.lower()):
            word = self.synonyms.get(word, word)
            counts[zlib.crc32(word.encode()) % self.dim] += 1.0
        norm = math.sqrt(sum(c * c for c in counts)) or 1.0
        return [c / norm for c in counts]

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return self._embed(texts)

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.calls += 1
        if self.fail:
            raise RuntimeError("modelo no disponible")
        return [self._vector(t) for t in texts]


class FakeReranker:
    """Puntúa por cuántas palabras de la pregunta aparecen en el pasaje; puede fallar a pedido."""

    name = "fake-reranker"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, list[str]]] = []

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        self.calls.append((query, list(passages)))
        if self.fail:
            raise RuntimeError("modelo no disponible")
        words = {w for w in query.lower().split() if len(w) > 3}
        return [float(sum(w in p.lower() for w in words)) for p in passages]
