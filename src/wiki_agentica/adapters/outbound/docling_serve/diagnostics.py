"""Chequeo de Docling Serve (``/health`` y ``/version``)."""

from __future__ import annotations

import httpx

from wiki_agentica.application.diagnostics import CheckResult, CheckStatus


def check_docling(base_url: str, api_key: str | None = None, timeout_s: float = 5.0) -> CheckResult:
    name = "docling_serve"
    headers = {"X-Api-Key": api_key} if api_key else {}
    try:
        with httpx.Client(base_url=base_url, headers=headers, timeout=timeout_s) as client:
            health = client.get("/health")
            health.raise_for_status()
            version = client.get("/version")
    except httpx.HTTPError as exc:
        return CheckResult(name, CheckStatus.ERROR, f"{base_url} no responde: {exc}")
    detail = f"{base_url} ok"
    if version.status_code == 200:
        info = version.json()
        detail += (
            f" (docling-serve {info.get('docling-serve', '?')}, docling {info.get('docling', '?')})"
        )
    return CheckResult(name, CheckStatus.OK, detail)
