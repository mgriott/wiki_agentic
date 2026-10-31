"""Diagnóstico del entorno (``wiki doctor``, ``/health``)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum


class CheckStatus(StrEnum):
    OK = "ok"
    WARN = "warn"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class CheckResult:
    name: str
    status: CheckStatus
    detail: str


HealthCheck = Callable[[], CheckResult]


def run_checks(checks: Sequence[HealthCheck]) -> list[CheckResult]:
    """Ejecuta cada chequeo aislado: un chequeo que lanza no impide los demás."""
    results: list[CheckResult] = []
    for check in checks:
        try:
            results.append(check())
        except Exception as exc:  # el diagnóstico debe informar, nunca romperse
            name = getattr(check, "__name__", "check")
            results.append(CheckResult(name, CheckStatus.ERROR, f"excepción: {exc}"))
    return results


def overall_status(results: Sequence[CheckResult]) -> CheckStatus:
    if any(r.status is CheckStatus.ERROR for r in results):
        return CheckStatus.ERROR
    if any(r.status is CheckStatus.WARN for r in results):
        return CheckStatus.WARN
    return CheckStatus.OK
