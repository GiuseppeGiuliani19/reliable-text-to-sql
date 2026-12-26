import numpy as np
import pytest

from reliable_sql.confidence import NEVER, Confidence, fit, out_of_fold, threshold_grid
from reliable_sql.guarantees import Scores, choose
from reliable_sql.validity import simulate


@pytest.fixture
def cases():
    rng = np.random.default_rng(0)
    signals = [{"utile": rng.normal(), "rumore": rng.normal(), "fisso": 1.0} for _ in range(400)]
    right = np.array([rng.random() < 1 / (1 + np.exp(-3 * s["utile"])) for s in signals])
    return signals, right, [f"db{i % 20}" for i in range(400)]


def test_confidence_uses_the_useful_signal(cases, tmp_path):
    model = fit(*cases)
    assert model.names == ("fisso", "rumore", "utile")
    assert abs(model.weights[2]) > 5 * abs(model.weights[1])
    assert model({"utile": 2.0, "rumore": 0.0, "fisso": 1.0}) > 0.9
    assert model(None) == NEVER
    model.save(tmp_path / "modello.json")
    again = Confidence.load(tmp_path / "modello.json")
    assert again(cases[0][0]) == pytest.approx(model(cases[0][0]))


def test_out_of_fold_never_sees_the_same_database(cases):
    # Ogni database ha una sua firma: chi la vede in stima la impara a memoria.
    _, _, databases = cases
    lucky = np.array([int(name[2:]) % 2 == 0 for name in databases])
    marked = [{f"firma{i}": float(name == f"db{i}") for i in range(20)} for name in databases]
    seen = np.array([fit(marked, lucky, databases)(row) for row in marked])
    unseen = out_of_fold(marked, lucky, databases)
    assert seen[lucky].mean() > seen[~lucky].mean() + 0.1
    assert unseen[lucky].mean() <= unseen[~lucky].mean()


def test_thresholds_are_increasing():
    grid = threshold_grid(np.random.default_rng(0).random(500))
    assert len(grid) == 40 and (np.diff(grid) > 0).all()


def test_simulation_matches_choosing_one_draw_at_a_time():
    rng = np.random.default_rng(5)
    databases = []
    for _ in range(30):
        confidence = rng.random(40)
        databases.append(Scores(confidence, (rng.random(40) > confidence**0.2).astype(int)))
    grid, alpha, delta, n, start = np.linspace(0, 0.9, 19), 0.2, 0.1, 25, 15
    draws = np.random.default_rng(0).multinomial(n, np.full(30, 1 / 30), size=60)
    outcome = simulate(databases, grid, start, alpha, delta, n, repetitions=60, seed=0)
    for name in ("G0", "G1", "G2"):
        silent = 0
        for draw in draws:
            picked = [d for d, times in zip(databases, draw, strict=True) for _ in range(times)]
            silent += choose(name, picked, grid, alpha, delta, start) is None
        assert outcome[name].silent == pytest.approx(silent / 60)
