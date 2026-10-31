"""Disposición del corpus en disco (§15.1)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from wiki_agentica.application.diagnostics import CheckResult, CheckStatus

WORKSPACE_DIRS: tuple[str, ...] = (
    "sources",
    "knowledge",
    "metadata",
    "artifacts",
    "reports",
    "staging",
    "quarantine",
    "notes",  # notas humanas escritas en Obsidian (F2-E3)
)


def ensure_data_layout(data_dir: Path, workspaces: tuple[str, ...]) -> None:
    """Crea ``db/`` y la estructura de cada workspace. Idempotente."""
    (data_dir / "db").mkdir(parents=True, exist_ok=True)
    for slug in workspaces:
        root = data_dir / "workspaces" / slug
        for name in WORKSPACE_DIRS:
            (root / name).mkdir(parents=True, exist_ok=True)


def check_data_dir(data_dir: Path) -> CheckResult:
    name = "data_dir"
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=data_dir, prefix=".doctor-"):
            pass
    except OSError as exc:
        return CheckResult(name, CheckStatus.ERROR, f"{data_dir}: no escribible ({exc})")
    return CheckResult(name, CheckStatus.OK, f"{data_dir.resolve()} escribible")
