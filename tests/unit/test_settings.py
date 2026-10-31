from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from wiki_agentica.bootstrap.settings import DEFAULT_SUPPORTED_FORMATS, Settings
from wiki_agentica.domain.states import PublicationPolicyMode, SourceFormat


def test_defaults_follow_the_brief() -> None:
    s = Settings()
    assert s.default_workspace == "default"
    assert s.publication_policy is PublicationPolicyMode.PROVISIONAL  # Q2
    assert s.fidelity_token_threshold == 0.90
    assert s.fidelity_numeric_threshold == 0.95
    assert s.chunk_max_chars == 1800
    assert s.llm_provider == "none"
    assert SourceFormat.LEGACY_OLE not in s.supported_formats  # Q4: legados rechazados
    assert s.supported_formats == DEFAULT_SUPPORTED_FORMATS


def test_env_overrides_and_derived_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("WIKI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WIKI_SUPPORTED_FORMATS", "pdf, DOCX,xlsx")
    monkeypatch.setenv("WIKI_MAX_UPLOAD_MB", "2")
    s = Settings()
    assert s.supported_formats == (SourceFormat.PDF, SourceFormat.DOCX, SourceFormat.XLSX)
    assert s.registry_db == tmp_path / "db" / "registry.sqlite"
    assert s.index_db.name == "index.sqlite"
    assert s.checkpoints_db.name == "checkpoints.sqlite"
    assert s.max_upload_bytes == 2 * 1024 * 1024


def test_invalid_values_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WIKI_SUPPORTED_FORMATS", "pdf,exe")
    with pytest.raises(ValidationError):
        Settings()
    monkeypatch.setenv("WIKI_SUPPORTED_FORMATS", "pdf")
    monkeypatch.setenv("WIKI_FIDELITY_TOKEN_THRESHOLD", "1.5")
    with pytest.raises(ValidationError):
        Settings()


def test_groq_key_is_read_from_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".env").write_text("WIKI_LLM_PROVIDER=groq\nGROQ_API_KEY=gsk_from_file\n")
    s = Settings()
    assert s.llm_provider == "groq"
    assert s.llm_api_key is not None
    assert s.llm_api_key.get_secret_value() == "gsk_from_file"
