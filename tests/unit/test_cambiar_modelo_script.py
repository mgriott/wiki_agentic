"""scripts/cambiar-modelo.sh con un .env falso y un reinicio simulado (ADR-037)."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "cambiar-modelo.sh"
KEY = "sk-ant-test-SECRETO-0123456789"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="requiere sh")


def _run(
    env_file: Path, *args: str, restart: str | None = None
) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("WIKI_")}
    env["WIKI_ENV_FILE"] = str(env_file)
    if restart:
        env["WIKI_RESTART_CMD"] = restart
    return subprocess.run(
        ["sh", str(SCRIPT), *args], env=env, capture_output=True, text=True, check=False
    )


def _env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text)
    return path


LOCAL = "WIKI_LLM_PROVIDER=ollama\nWIKI_LLM_MODEL=gemma4:26b\nWIKI_LLM_BASE_URL=http://x:11434/v1\n"


def test_switch_to_claude_replaces_the_line_and_restarts(tmp_path: Path) -> None:
    env = _env(tmp_path, f"{LOCAL}ANTHROPIC_API_KEY={KEY}\n")
    marker = tmp_path / "reiniciado"
    result = _run(env, "claude", restart=f"touch {marker}")
    assert result.returncode == 0, result.stderr
    lines = env.read_text().splitlines()
    assert lines.count("WIKI_LLM_PROVIDER=anthropic") == 1
    assert not any(line.startswith("WIKI_LLM_PROVIDER=ollama") for line in lines)
    assert marker.exists()
    assert KEY not in result.stdout + result.stderr


def test_switching_twice_does_not_duplicate_lines(tmp_path: Path) -> None:
    env = _env(tmp_path, f"{LOCAL}ANTHROPIC_API_KEY={KEY}\n")
    for target in ("claude", "ollama", "claude", "ollama"):
        assert _run(env, target, restart="true").returncode == 0
    assert env.read_text().count("WIKI_LLM_PROVIDER=") == 1
    assert "WIKI_LLM_PROVIDER=ollama" in env.read_text()


def test_missing_trailing_newline_and_missing_variable(tmp_path: Path) -> None:
    env = _env(
        tmp_path, f"WIKI_LLM_MODEL=m\nWIKI_LLM_BASE_URL=http://x/v1\nANTHROPIC_API_KEY={KEY}"
    )
    assert _run(env, "claude", restart="true").returncode == 0
    lines = env.read_text().splitlines()
    assert f"ANTHROPIC_API_KEY={KEY}" in lines  # la última línea no se pegó con la nueva
    assert lines[-1] == "WIKI_LLM_PROVIDER=anthropic"


@pytest.mark.parametrize("key_line", ["", "ANTHROPIC_API_KEY=\n", 'ANTHROPIC_API_KEY=""\n'])
def test_claude_refuses_without_a_key(tmp_path: Path, key_line: str) -> None:
    env = _env(tmp_path, LOCAL + key_line)
    before = env.read_text()
    result = _run(env, "claude", restart="true")
    assert result.returncode != 0 and "ANTHROPIC_API_KEY" in result.stderr
    assert env.read_text() == before


def test_ollama_requires_url_and_model(tmp_path: Path) -> None:
    env = _env(tmp_path, f"WIKI_LLM_PROVIDER=anthropic\nANTHROPIC_API_KEY={KEY}\n")
    result = _run(env, "ollama", restart="true")
    assert result.returncode != 0 and "WIKI_LLM_BASE_URL" in result.stderr
    assert "WIKI_LLM_PROVIDER=anthropic" in env.read_text()


def test_status_never_prints_the_key(tmp_path: Path) -> None:
    with_key = _run(_env(tmp_path, f"{LOCAL}ANTHROPIC_API_KEY={KEY}\n"), "estado")
    assert "clave guardada" in with_key.stdout and KEY not in with_key.stdout + with_key.stderr
    sub = tmp_path / "otro"
    sub.mkdir()
    without = _run(_env(sub, LOCAL), "estado")
    assert "SIN clave" in without.stdout and "En uso: ollama" in without.stdout


def test_unknown_command_fails(tmp_path: Path) -> None:
    assert _run(_env(tmp_path, LOCAL), "otra").returncode != 0
    assert _run(_env(tmp_path, LOCAL)).returncode != 0
