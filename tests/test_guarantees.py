import numpy as np
import pytest

from reliable_sql.guarantees import (
    OwnDatabase,
    Scores,
    choose,
    excess,
    in_order,
    log_capital,
    passes_by_question,
    risk_and_coverage,
)

GRID = np.array([0.0, 0.5, 0.9])


def test_excess_counts_only_given_answers():
    scores = Scores(np.array([0.95, 0.6, 0.2, 0.1]), np.array([0, 1, 1, 1]))
    # Soglia 0,9: una risposta giusta. Soglia 0,5: una giusta e una sbagliata.
    np.testing.assert_allclose(excess(scores, GRID, 0.1), [0.75 - 0.1, 0.5 - 0.1, -0.1])
    assert excess(scores, np.array([0.99]), 0.1)[0] == 0  # tace: nessun errore e nessun merito


def test_risk_can_weigh_databases_or_questions():
    small = Scores(np.array([1.0]), np.array([1]))
    large = Scores(np.ones(9), np.zeros(9))
    risk, coverage = risk_and_coverage([small, large], GRID)
    assert risk[0] == pytest.approx(0.5) and coverage[0] == 1
    risk, coverage = risk_and_coverage([small, large], GRID, by_question=True)
    assert risk[0] == pytest.approx(0.1) and coverage[0] == pytest.approx(1)


def test_silence_has_no_error():
    risk, coverage = risk_and_coverage([Scores(np.array([0.2]), np.array([1]))], np.array([0.9]))
    assert risk[0] == 0 and coverage[0] == 0


def test_order_stops_at_the_first_failure():
    assert in_order(np.array([True, False, True, True]), start=3) == 2
    assert in_order(np.array([True, True, True, False]), start=3) is None
    assert in_order(np.array([True, True, True, False]), start=2) == 0


def test_capital_ignores_the_order_of_databases():
    values = np.random.default_rng(0).uniform(-0.1, 0.9, (30, 4))
    np.testing.assert_allclose(log_capital(values, 0.1), log_capital(values[::-1], 0.1))


def test_capital_is_a_fair_bet_when_the_risk_is_exactly_alpha():
    # Al confine dell'ipotesi il capitale atteso è 1: è ciò che rende valida la garanzia.
    rng = np.random.default_rng(1)
    values = (rng.random((12, 40_000)) < 0.1) - 0.1
    assert np.exp(log_capital(values, 0.1)).mean() == pytest.approx(1, abs=0.05)


def _family(rng, n, spread):
    """Database simulati: la qualità del modello cambia da uno all'altro di `spread`."""
    databases = []
    for _ in range(n):
        shift, size = rng.normal(0, spread), rng.integers(20, 80)
        confidence = rng.random(size)
        right = 1 / (1 + np.exp(-(8 * confidence - 2 + shift)))
        databases.append(Scores(confidence, (rng.random(size) > right).astype(int)))
    return databases


def _failures(name, spread, repetitions=300, alpha=0.1, delta=0.1):
    grid = np.linspace(0, 0.95, 39)
    rng = np.random.default_rng(7)
    risk, _ = risk_and_coverage(_family(rng, 20_000, spread), grid)
    failed = given = 0
    for _ in range(repetitions):
        chosen = choose(name, _family(rng, 40, spread), grid, alpha, delta, start=34)
        given += chosen is not None
        failed += chosen is not None and risk[chosen] > alpha
    return failed / repetitions, given / repetitions


def test_only_the_database_guarantee_survives_different_databases():
    limit = 0.1 + 3 * np.sqrt(0.1 * 0.9 / 300)  # delta più l'errore di simulazione
    by_question, _ = _failures("G1", spread=1.5)
    by_database, given = _failures("G2", spread=1.5)
    assert by_question > limit
    assert by_database <= limit
    assert given > 0.5  # e non perché tace sempre


def test_question_guarantee_is_fine_when_databases_are_alike():
    failed, given = _failures("G1", spread=0)
    assert failed <= 0.1 + 3 * np.sqrt(0.1 * 0.9 / 300) and given > 0.9


def test_question_guarantee_needs_enough_answers():
    few = [Scores(np.ones(10), np.zeros(10))]
    many = [Scores(np.ones(30), np.zeros(30))]
    assert not passes_by_question(few, GRID, 0.1, 0.1).any()
    assert passes_by_question(many, GRID, 0.1, 0.1).all()


def test_own_database_opens_after_enough_right_answers_and_stays_valid():
    rng = np.random.default_rng(3)
    own = OwnDatabase(GRID, alpha=0.1, delta=0.1, start=2)
    assert own.threshold is None
    while own.threshold != 0.0:
        own.add(1.0, False)
    assert 20 <= own.checked <= 60

    # Errore vero 15% contro 10% promesso: controllando a ogni passo si sbaglia al massimo il 10%.
    fooled = 0
    for _ in range(300):
        own = OwnDatabase(np.array([0.0]), alpha=0.1, delta=0.1, start=0)
        for wrong in rng.random(200) < 0.15:
            own.add(1.0, bool(wrong))
        fooled += own.threshold is not None
    assert fooled / 300 <= 0.1


def test_own_database_ignores_questions_left_unanswered():
    own = OwnDatabase(np.array([0.5]), alpha=0.1, delta=0.1, start=0)
    own.add(0.2, True)
    assert own.log_capital()[0] == pytest.approx(0)
