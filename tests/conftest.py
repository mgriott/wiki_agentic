from __future__ import annotations

import pytest

from tests.fakes.system import FakeClock, SequentialIds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def ids() -> SequentialIds:
    return SequentialIds()


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Las pruebas nunca leen el .env del desarrollador ni variables WIKI_* reales."""
    import os

    for key in list(os.environ):
        if key.startswith("WIKI_"):
            monkeypatch.delenv(key)
    monkeypatch.chdir(tmp_path_factory.mktemp("cwd"))
