from pathlib import Path

import numpy as np
import pytest

from reliable_sql.data import Question, sample, split_databases
from reliable_sql.prompts import extract_sql, generation
from reliable_sql.retrieval import Examples, Match, values_in_question
from reliable_sql.schema import read_schema


def question(text, database="altro", gold=None):
    return Question(text, database, text, gold or f"select '{text}'", Path("x"))


def letters(texts):
    vectors = np.array([[t.count(c) + 1e-3 for c in "abc"] for t in texts], dtype="float32")
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def test_examples_never_come_from_the_same_database():
    pool = [question("aaa", "mio"), question("aab"), question("bbb"), question("aa c")]
    [found] = Examples(pool, letters).similar([question("aaa", "mio")], 2)
    assert [example.text for example, _ in found] == ["aab", "aa c"] or [
        example.text for example, _ in found
    ] == ["aa c", "aab"]
    assert found[0][1] >= found[1][1]


def test_examples_with_the_same_query_are_used_once():
    pool = [question("aaa", gold="select 1"), question("aab", gold="select 1"), question("bbb")]
    [found] = Examples(pool, letters).similar([question("a", "mio")], 2)
    assert [example.gold for example, _ in found] == ["select 1", "select 'bbb'"]


def test_values_are_found_only_as_whole_words(shop):
    assert values_in_question(shop, "How many clients live in palermo?") == [
        Match("clienti", "citta", "Palermo")
    ]
    assert values_in_question(shop, "Who is Annabel?") == []


def test_prompt_has_schema_values_examples_and_question(shop):
    messages = generation(
        "Who lives in Roma?",
        read_schema(shop),
        [("vicina", "select 1"), ("lontana", "select 2")],
        [Match("clienti", "citta", "Roma")],
    )
    text = messages[1]["content"]
    assert text.index("lontana") < text.index("vicina") < text.index("clienti(")
    assert "clienti.citta contains 'Roma'" in text
    assert text.endswith("Question: Who lives in Roma?\nSQL:")


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("```sql\nSELECT a\nFROM t;\n```", "SELECT a FROM t"),
        ("Here it is: SELECT a FROM t; This works because", "SELECT a FROM t"),
        ("SELECT ';' FROM t; DROP TABLE t", "SELECT ';' FROM t"),
        ("WITH x AS (SELECT 1) SELECT * FROM x", "WITH x AS (SELECT 1) SELECT * FROM x"),
        ("SELECT a -- perché\nFROM t", "SELECT a FROM t"),
        ("non lo so", "non lo so"),
    ],
)
def test_extract_sql(answer, expected):
    assert extract_sql(answer) == expected


def test_database_roles_do_not_overlap_and_sampling_is_stable():
    questions = [question(f"{d}{i % 5}", f"d{d}") for d in range(60) for i in range(8)]
    tuning, fitting = split_databases(questions)
    assert len(tuning) == 40 and len(fitting) == 20 and not set(tuning) & set(fitting)
    chosen = sample(questions, fitting, 3)
    assert chosen == sample(questions[::-1][::-1], fitting, 3)
    assert len(chosen) == 60 and len({q.gold for q in chosen}) == 60
