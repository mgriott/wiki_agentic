"""Chequeo de SQLite + FTS5 (BM25 nativo, ADR-005)."""

from __future__ import annotations

import sqlite3

from wiki_agentica.application.diagnostics import CheckResult, CheckStatus


def check_sqlite_fts5() -> CheckResult:
    name = "sqlite_fts5"
    try:
        with sqlite3.connect(":memory:") as conn:
            conn.execute(
                "CREATE VIRTUAL TABLE t USING fts5(x, tokenize='unicode61 remove_diacritics 2')"
            )
            conn.execute("INSERT INTO t(x) VALUES ('canción')")
            row = conn.execute("SELECT bm25(t) FROM t WHERE t MATCH 'cancion'").fetchone()
    except sqlite3.Error as exc:
        return CheckResult(name, CheckStatus.ERROR, f"FTS5 no disponible: {exc}")
    if row is None:
        return CheckResult(name, CheckStatus.ERROR, "FTS5 no elimina diacríticos como se espera")
    return CheckResult(name, CheckStatus.OK, f"SQLite {sqlite3.sqlite_version} con FTS5 y bm25()")
