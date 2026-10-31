"""Integración real contra Docling Serve (``-m docling_live``; no corre en CI).

Requiere Docling en ``LIVE_DOCLING_URL`` (por defecto 127.0.0.1:5001) y
``LIVE_RAPTURE_PDF`` apuntando a Rapture.pdf.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from tests.fakes.system import FakeClock
from wiki_agentica.adapters.outbound.docling_serve.client import DoclingServeConverter
from wiki_agentica.adapters.outbound.extractors.reference import CompositeReferenceExtractor
from wiki_agentica.application.ports import ConversionOptions
from wiki_agentica.domain.fidelity import assess_fidelity
from wiki_agentica.domain.markdown import normalize_markdown
from wiki_agentica.domain.pages import split_page_markers
from wiki_agentica.domain.states import FidelityOutcome, SourceFormat

RAPTURE_SHA = "152f937573b4008198952f2b71492c20a8b05a95bc4a401d132e768c269fa79b"
pytestmark = pytest.mark.docling_live


@pytest.fixture
def rapture() -> Path:
    path = Path(os.environ.get("LIVE_RAPTURE_PDF", ""))
    if not path.is_file():
        pytest.skip("defina LIVE_RAPTURE_PDF")
    return path


def test_rapture_hash(rapture: Path) -> None:
    assert hashlib.sha256(rapture.read_bytes()).hexdigest() == RAPTURE_SHA


async def test_rapture_end_to_end_conversion(rapture: Path) -> None:
    url = os.environ.get("LIVE_DOCLING_URL", "http://127.0.0.1:5001")
    converter = DoclingServeConverter(url, FakeClock(), timeout_s=600)
    result = await converter.convert(
        rapture, source_format=SourceFormat.PDF, options=ConversionOptions()
    )
    assert result.status == "success"
    assert result.docling_json is not None
    clean, page_map = split_page_markers(normalize_markdown(result.markdown).text)
    assert page_map is not None
    assert page_map.page_count == len(result.docling_json["pages"])
    reference = CompositeReferenceExtractor().extract(rapture, SourceFormat.PDF)
    report = assess_fidelity(clean, reference)
    assert report.outcome is FidelityOutcome.PASSED, report
