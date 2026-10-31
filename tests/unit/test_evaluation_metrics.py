from __future__ import annotations

import math

import pytest

from wiki_agentica.domain.evaluation import (
    ndcg_at,
    normalize_quote,
    percentile,
    precision_at,
    recall_at,
    reciprocal_rank,
)

RANKING = ["a", "b", "c", "d"]


def test_normalize_quote_ignores_markdown_escapes_spacing_and_case() -> None:
    assert normalize_quote("En\\_en  Yuma,\n Arizona") == "en_en yuma, arizona"


def test_recall_counts_evidence_pieces_found_by_any_of_their_chunks() -> None:
    evidence = [frozenset({"c", "x"}), frozenset({"z"})]
    assert recall_at(RANKING, evidence, 2) == 0.0
    assert recall_at(RANKING, evidence, 3) == 0.5
    assert recall_at(RANKING, [], 3) == 0.0


def test_precision_and_reciprocal_rank() -> None:
    relevant = {"b": 2, "d": 1}
    assert precision_at(RANKING, relevant, 4) == 0.5
    assert reciprocal_rank(RANKING, relevant) == 0.5
    assert reciprocal_rank(RANKING, {"z": 2}) == 0.0


def test_ndcg_is_one_for_ideal_order_and_uses_grades() -> None:
    assert ndcg_at(["b", "d", "a"], {"b": 2, "d": 1}, 3) == pytest.approx(1.0)
    swapped = ndcg_at(["d", "b", "a"], {"b": 2, "d": 1}, 3)
    ideal = 3 + 1 / math.log2(3)
    assert swapped == pytest.approx((1 + 3 / math.log2(3)) / ideal)
    assert ndcg_at(RANKING, {}, 3) == 0.0


def test_percentile_interpolates() -> None:
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([5], 95) == 5
    assert percentile([], 50) == 0.0
