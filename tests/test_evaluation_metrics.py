"""Testy metrik kvality vyhledávání: recall, MRR a nDCG nad pořadím jednotek."""

from __future__ import annotations

from dataclasses import asdict

import pytest

from evaluation_metrics import (
    Metrics,
    mean_metrics,
    ndcg_at,
    recall_at,
    reciprocal_rank_at,
    score_ranking,
)
from law_model import UnitKind, UnitRef


def unit(number: int) -> UnitRef:
    return UnitRef("cz/sb/2012/89", UnitKind.PARAGRAPH, str(number))


SOUGHT = unit(1)
ALSO_SOUGHT = unit(2)
OTHERS = [unit(number) for number in range(100, 130)]


def test_recall_is_the_share_of_relevant_units_within_the_cutoff() -> None:
    ranking = [SOUGHT, *OTHERS[:5], ALSO_SOUGHT]

    assert recall_at(ranking, frozenset({SOUGHT, ALSO_SOUGHT}), 5) == 0.5


def test_recall_is_zero_when_the_relevant_unit_lies_below_the_cutoff() -> None:
    ranking = [*OTHERS[:5], SOUGHT]

    assert recall_at(ranking, frozenset({SOUGHT}), 5) == 0.0


def test_reciprocal_rank_is_one_over_the_position_of_the_first_relevant_unit() -> None:
    ranking = [*OTHERS[:3], SOUGHT, ALSO_SOUGHT]

    assert reciprocal_rank_at(ranking, frozenset({SOUGHT, ALSO_SOUGHT}), 10) == 0.25


def test_reciprocal_rank_is_zero_when_no_relevant_unit_is_within_the_cutoff() -> None:
    ranking = [*OTHERS[:10], SOUGHT]

    assert reciprocal_rank_at(ranking, frozenset({SOUGHT}), 10) == 0.0


def test_ndcg_is_one_when_the_relevant_units_lead_the_ranking() -> None:
    ranking = [SOUGHT, ALSO_SOUGHT, *OTHERS[:8]]

    assert ndcg_at(ranking, frozenset({SOUGHT, ALSO_SOUGHT}), 10) == 1.0


def test_ndcg_discounts_a_relevant_unit_by_the_logarithm_of_its_position() -> None:
    ranking = [OTHERS[0], SOUGHT]

    assert ndcg_at(ranking, frozenset({SOUGHT}), 10) == pytest.approx(0.6309, abs=1e-4)


def test_ndcg_is_measured_against_the_best_ranking_of_all_relevant_units() -> None:
    ranking = [SOUGHT, *OTHERS[:9]]

    assert ndcg_at(ranking, frozenset({SOUGHT, ALSO_SOUGHT}), 10) == pytest.approx(0.6131, abs=1e-4)


def test_ndcg_is_zero_without_a_relevant_unit_within_the_cutoff() -> None:
    assert ndcg_at(OTHERS[:10], frozenset({SOUGHT}), 10) == 0.0


def test_score_ranking_measures_every_metric_at_its_cutoff() -> None:
    ranking = [*OTHERS[:6], SOUGHT, *OTHERS[6:20]]

    assert asdict(score_ranking(ranking, frozenset({SOUGHT}))) == pytest.approx(
        asdict(
            Metrics(
                ndcg_at_10=1 / 3,
                recall_at_1=0.0,
                recall_at_5=0.0,
                recall_at_10=1.0,
                recall_at_20=1.0,
                mrr_at_10=1 / 7,
            )
        )
    )


def test_mean_metrics_averages_each_metric_over_the_queries() -> None:
    found_first = score_ranking([SOUGHT], frozenset({SOUGHT}))
    not_found = score_ranking(OTHERS[:20], frozenset({SOUGHT}))

    assert mean_metrics([found_first, not_found]) == Metrics(
        ndcg_at_10=0.5,
        recall_at_1=0.5,
        recall_at_5=0.5,
        recall_at_10=0.5,
        recall_at_20=0.5,
        mrr_at_10=0.5,
    )


def test_mean_metrics_of_no_query_is_refused() -> None:
    with pytest.raises(ValueError, match="žádný dotaz"):
        mean_metrics([])
