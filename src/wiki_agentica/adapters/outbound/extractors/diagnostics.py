"""Chequeo de las herramientas de referencia para fidelidad (poppler-utils, §12)."""

from __future__ import annotations

import shutil
import subprocess

from wiki_agentica.application.diagnostics import CheckResult, CheckStatus


def check_poppler() -> CheckResult:
    name = "poppler"
    missing = [tool for tool in ("pdftotext", "pdfinfo") if shutil.which(tool) is None]
    if missing:
        return CheckResult(
            name,
            CheckStatus.WARN,
            f"faltan {', '.join(missing)}: la fidelidad de PDF será 'no verificable' "
            "(instalar poppler-utils)",
        )
    proc = subprocess.run(["pdftotext", "-v"], capture_output=True, text=True, check=False)
    version = (proc.stderr or proc.stdout).splitlines()[0] if (proc.stderr or proc.stdout) else "?"
    return CheckResult(name, CheckStatus.OK, f"pdftotext/pdfinfo disponibles ({version})")
