from __future__ import annotations

from wiki_agentica.application.diagnostics import (
    CheckResult,
    CheckStatus,
    overall_status,
    run_checks,
)


def _ok() -> CheckResult:
    return CheckResult("ok", CheckStatus.OK, "bien")


def _boom() -> CheckResult:
    raise RuntimeError("se rompió")


def test_failing_check_is_reported_without_stopping_others() -> None:
    results = run_checks([_boom, _ok])
    assert [r.status for r in results] == [CheckStatus.ERROR, CheckStatus.OK]
    assert results[0].name == "_boom"
    assert "se rompió" in results[0].detail


def test_overall_status_takes_the_worst() -> None:
    warn = CheckResult("w", CheckStatus.WARN, "")
    err = CheckResult("e", CheckStatus.ERROR, "")
    assert overall_status([_ok()]) is CheckStatus.OK
    assert overall_status([_ok(), warn]) is CheckStatus.WARN
    assert overall_status([warn, err]) is CheckStatus.ERROR
