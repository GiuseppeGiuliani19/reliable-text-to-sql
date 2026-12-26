"""Prove e risposte dal vivo devono arrivare all'app nella stessa forma, con gli stessi indizi."""

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from reliable_sql.analysis import Case, build
from reliable_sql.data import Question
from reliable_sql.export import export_questions, overview
from reliable_sql.instances import instances
from reliable_sql.live import Answerer, Settings
from reliable_sql.pipeline import Setup
from reliable_sql.trace import table
from reliable_sql.vote import Attempt, signals, vote

GOOD, BAD = "select count(*) from clienti", "select count(*) from ordini where totale > 30"
SETUP = Setup("prova", examples=1, values=True, samples=2)


@pytest.fixture(scope="module")
def library():
    return Question("train-1", "altro", "How many singers are there?", "select count(*) from s", "")


@pytest.fixture
def found(shop, tmp_path):
    """Gli indizi veri di una votazione: due tentativi d'accordo e uno no."""
    tried = [Attempt(GOOD, (-0.1, -0.2), True), Attempt(GOOD, (-0.1,), False)]
    result = vote([*tried, Attempt(BAD, (-2.0,), False)], shop, instances(shop, tmp_path / "a"))
    return result, signals(result, 7, 0.5) | {"second_look": 1.0}


@pytest.fixture
def system(found):
    _, clues = found
    rng = np.random.default_rng(0)
    cases = []
    for i in range(200):
        quality = rng.random()
        mixed = {name: value + quality for name, value in clues.items()}
        right = bool(rng.random() < quality)
        cases.append(Case(str(i), f"db{i % 20}", mixed, right, right))
    return build(cases)


def test_table_shows_a_few_rows_and_explains_failures(shop):
    shown = table(shop, "select nome, x'00ff' as foto from clienti")
    assert shown == {
        "columns": ["nome", "foto"],
        "rows": [["Anna", "(2 byte)"], ["Bruno", "(2 byte)"], ["Carla", "(2 byte)"]],
        "total": 3,
    }
    assert "error" in table(shop, "delete from clienti")


def test_exported_question_has_the_whole_path(shop, tmp_path, library, system, found):
    result, clues = found
    questions = [
        Question("q1", "negozio", "How many customers from Palermo?", GOOD, shop),
        Question("q2", "negozio", "Broken one", GOOD, shop),
    ]
    answers = tmp_path / "answers.jsonl"
    texts = {"q1": [[GOOD, [-0.1], True], [GOOD, [-0.1], False]], "q2": [["boh", [-0.1], True]]}
    answers.write_text(
        "\n".join(
            json.dumps({"id": i, "examples": ["train-1"], "similarity": 0.5, "answers": a})
            for i, a in texts.items()
        ),
        "utf-8",
    )
    groups = [[result.attempts[g.representative].sql, len(g.members)] for g in result.groups]
    evaluated = {"q1": {"sql": GOOD, "groups": groups}, "q2": {"sql": None, "groups": []}}
    cases = [Case("q1", "negozio", clues, True, True), Case("q2", "negozio", None, False, False)]
    export_questions(
        system, questions, cases, tmp_path / "site", answers, evaluated, {"train-1": library}
    )
    page = json.loads((tmp_path / "site/db/negozio.json").read_text("utf-8"))
    first, second = page["questions"]
    assert "clienti(" in page["schema"]
    assert first["values"] == [["clienti", "citta", "Palermo"]]
    assert first["examples"][0]["database"] == "altro"
    assert first["result"]["rows"] == first["gold_result"]["rows"] == [[3]]
    assert 0 < first["confidence"] < 1 and set(first["effects"]) >= {"accordo", "sicurezza"}
    assert second["sql"] is None and second["confidence"] == -1 and second["failed_sql"] == "boh"

    summary = overview(system, cases, {})
    [zone] = summary["databases"]
    assert [row[0] for row in zone["questions"]] == ["q1", "q2"]
    assert summary["certificates"]["20"]["threshold"] is None  # un solo database non basta


def test_live_answer_uses_the_same_signals_as_the_study(shop, tmp_path, library, system, found):
    _, clues = found

    class FakeLLM:
        def answer(self, requests):
            tried = [(GOOD, (-0.1, -0.2), True), (GOOD, (-0.1,), False), (BAD, (-2.0,), False)]
            return [[SimpleNamespace(text=t, logprobs=p, greedy=g) for t, p, g in tried]]

        def yes(self, prompts):
            return [1.0]

    answerer = object.__new__(Answerer)
    answerer.settings = Settings(SETUP, system.confidence, system.thresholds, {})
    answerer.altered, answerer.llm = tmp_path / "altered", FakeLLM()
    answerer.index = SimpleNamespace(similar=lambda questions, k: [[(library, 0.5)]])
    answer = answerer(shop, "  Quanti   clienti ci sono? ")
    assert answer["question"] == "Quanti clienti ci sono?"
    assert answer["sql"] == GOOD and answer["groups"] == [[GOOD, 2], [BAD, 1]]
    assert answer["result"]["rows"] == [[3]]
    # Colonne del database: 3 di clienti e 4 di ordini, come nella fixture.
    assert answer["confidence"] == pytest.approx(system.confidence(clues), abs=1e-4)


def test_published_app_has_exactly_the_databases_it_lists():
    """Senza questi file l'app online si apre vuota; quelli in più sono avanzi di prove vecchie."""
    site = Path(__file__).parents[1] / "app" / "data"
    listed = json.loads((site / "overview.json").read_text("utf-8"))["databases"]
    assert {path.stem for path in (site / "db").glob("*.json")} == {zone["name"] for zone in listed}
