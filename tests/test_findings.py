"""Le regole dei verdetti sono scritte nella specifica: qui si controlla che il codice le applichi."""

import pytest

from reliable_sql.findings import (
    HALF,
    NO,
    OPEN,
    YES,
    away_verdict,
    guarantees_verdict,
    own_verdict,
    signals_verdict,
    usable_certificates,
)


@pytest.mark.parametrize(
    ("low", "high", "verdict"), [(0.01, 0.05, YES), (-0.05, -0.01, NO), (-0.01, 0.05, OPEN)]
)
def test_signals_need_the_whole_interval_on_one_side(low, high, verdict):
    gap = {"mean": 0.0, "low": low, "high": high}
    name = "accordo sui dati alterati - probabilità dei token"
    assert signals_verdict({"differences": {name: gap}}) == verdict


@pytest.mark.parametrize(
    ("by_question", "by_database", "answers", "verdict"),
    [
        (0.30, 0.05, 0.2, YES),
        (0.30, 0.112, 0.2, YES),  # dentro l'errore di simulazione
        (0.30, 0.20, 0.2, HALF),
        (0.05, 0.05, 0.2, HALF),
        (0.05, 0.20, 0.2, NO),
        (0.30, 0.05, 0.6, HALF),  # regge, ma non costa risposte
    ],
)
def test_guarantee_per_question_must_fail_and_per_database_must_hold(
    by_question, by_database, answers, verdict
):
    row = {
        "G1": {"broken": by_question, "answers": 0.5},
        "G2": {"broken": by_database, "answers": answers},
    }
    assert guarantees_verdict({"trials": 2000, "by_alpha": {"0.1": row, "0.15": row}}) == verdict


@pytest.mark.parametrize(
    ("share", "checked", "verdict"), [(0.5, 50, YES), (0.4, 20, NO), (0.9, 51, NO), (0, None, NO)]
)
def test_own_database_counts_half_of_them_within_fifty_checks(share, checked, verdict):
    other = {"alpha": 0.3, "share_certified": 1.0, "median_checked": 5}
    row = {"alpha": 0.15, "share_certified": share, "median_checked": checked}
    assert own_verdict([other, row]) == verdict


def moved(risk, coverage):
    row = {"alpha": 0.15, "threshold": 0.9, "risk": risk, "coverage": coverage}
    return {"certificates": [{"alpha": 0.1, "threshold": None}, row | {"arena_coverage": 0.6}]}


@pytest.mark.parametrize(
    ("bird", "termite", "verdict"),
    [
        (moved(0.4, 0.1), moved(0.3, 0.2), YES),
        (moved(0.4, 0.5), moved(0.3, 0.2), HALF),
        (moved(0.4, 0.1), moved(0.1, 0.2), HALF),
        (moved(None, 0.0), moved(None, 0.0), HALF),  # tace sempre: se ne accorge, e non sbaglia
        (moved(0.4, 0.5), moved(0.1, 0.5), NO),
    ],
)
def test_elsewhere_the_error_must_grow_and_the_answers_must_drop(bird, termite, verdict):
    assert away_verdict({"bird": bird, "termite": termite}) == verdict


def test_strictest_available_threshold_replaces_missing_ones():
    rows = [
        {"alpha": a, "threshold": t}
        for a, t in ((0.1, None), (0.15, None), (0.2, 0.9), (0.25, 0.8))
    ]
    assert usable_certificates(rows) == [{"alpha": 0.2, "threshold": 0.9}]
    assert usable_certificates(rows[:2]) == []
