import numpy as np
import pytest

from reliable_sql import analysis
from reliable_sql.analysis import Case, auroc, build, by_database, interval


def _cases(rng, prefix, n_databases, shift=0.0):
    cases = []
    for d in range(n_databases):
        for q in range(30):
            quality = rng.random()
            right = bool(rng.random() < quality ** (0.25 + shift))
            signals = {
                "agreement_altered": quality,
                "agreement": min(1.0, quality + rng.random() / 3),
                "logprob_mean": rng.normal(quality, 1),
                "logprob_sum": rng.normal(quality, 1),
                "conditions": rng.normal(-quality, 1),
                "margin": quality,
                "entropy": -quality,
                "greedy_agrees": 1.0,
                "second_look": rng.normal(quality),
            }
            broken = rng.random() < 0.02
            cases.append(
                Case(
                    f"{prefix}{d}-{q}", f"{prefix}{d}", None if broken else signals,
                    right and not broken, right and not broken,
                )
            )  # fmt: skip
    return cases


@pytest.fixture(scope="module")
def study():
    rng = np.random.default_rng(0)
    system = build(_cases(rng, "train", 40))
    arena = _cases(rng, "arena", 40)
    confidence = np.array([system.confidence(case.signals) for case in arena])
    return system, arena, by_database(arena, confidence, "strict")


def test_auroc_counts_well_ordered_pairs():
    right = np.array([1, 1, 0, 0])
    assert auroc(np.array([4, 3, 2, 1]), right) == 1
    assert auroc(np.array([1, 1, 1, 1]), right) == 0.5
    assert np.isnan(auroc(np.array([1, 2, 3, 4]), np.ones(4)))


def test_interval_depends_on_databases_and_not_on_questions():
    # Due database opposti con mille domande ciascuno: le osservazioni utili sono due, non duemila.
    found = interval(np.repeat([0.0, 1.0], 1000), ["a"] * 1000 + ["b"] * 1000)
    assert (found["mean"], found["low"], found["high"]) == (0.5, 0, 1)


def test_signals_are_ranked(study):
    system, arena, _ = study
    found = analysis.error_signals(system, arena)
    signals = found["signals"]
    assert signals["agreement_altered"]["auroc"] > signals["logprob_mean"]["auroc"]
    assert found["direction"]["entropy"] == -1  # più disaccordo, meno fiducia
    assert found["differences"]["accordo sui dati alterati - probabilità dei token"]["low"] > 0


def test_guarantees_cover_every_error_and_size(study):
    system, _, databases = study
    found = analysis.guarantees(system, databases, "strict", repetitions=200)
    assert set(found["by_alpha"]) == {str(alpha) for alpha in analysis.ALPHAS}
    assert found["by_alpha"]["0.2"]["G2"]["broken"] <= 0.17
    answers = [found["by_alpha"][str(a)]["G2"]["answers"] for a in analysis.ALPHAS]
    assert answers[-1] > answers[0]


def test_broken_queries_are_never_answered(study):
    system, arena, databases = study
    failed = sum(case.signals is None for case in arena)
    answered = sum((s.confidence >= system.thresholds[0]).sum() for s in databases)
    assert failed > 0 and answered <= len(arena) - failed


def test_certificate_and_own_database(study):
    system, arena, databases = study
    given = analysis.certificate(system, databases, 0.2)
    assert given["risk"] <= 0.2 and given["coverage"] > 0.1
    own = analysis.own_database(system, databases, 0.2, runs=10)
    assert len(own["databases"]) == 40 and own["median_checked"] >= 10
    far = analysis.away(system, arena, [given, {"alpha": 0.05, "threshold": None}])
    assert far["certificates"][0]["risk"] == pytest.approx(given["risk"])
    assert far["certificates"][0]["risk_low"] < given["risk"] < far["certificates"][0]["risk_high"]
    assert far["certificates"][0]["errors"] < far["certificates"][0]["answers"]
    assert far["certificates"][1]["threshold"] is None


def test_recheck_does_not_trust_a_few_right_answers():
    few = analysis.recheck([{"answers": 2, "errors": 0}] * 20 + [{"answers": 2, "errors": 2}], 0.1)
    many = analysis.recheck([{"answers": 200, "errors": 2}] * 20, 0.1)
    assert few["share_certified"] < 0.97 < many["share_certified"]
    assert many["mean_risk"] == pytest.approx(0.01, abs=0.002)
    assert many["broken"] <= analysis.DELTA and few["broken"] <= analysis.DELTA


def test_recheck_agrees_with_the_guarantee_of_the_app():
    rows = [{"answers": 5000, "errors": 0}] * 10
    own = analysis.OwnDatabase(np.array([0.5]), 0.15, analysis.DELTA, 0)
    while own.threshold is None:
        own.add(1.0, False)
    assert analysis.recheck(rows, 0.15)["median_checked"] == own.checked == 22
