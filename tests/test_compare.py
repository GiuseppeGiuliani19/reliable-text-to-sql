import pytest

from reliable_sql.compare import fingerprint, is_ordered, same_result


@pytest.mark.parametrize(
    ("gold", "other", "ordered", "expected"),
    [
        ([(1, "a"), (2, "b")], [(2, "b"), (1, "a")], False, True),
        ([(1, "a"), (2, "b")], [(2, "b"), (1, "a")], True, False),
        ([(1, "a"), (2, "b")], [("a", 1), ("b", 2)], True, True),  # colonne scambiate
        ([(1, "a"), (2, "b")], [("b", 1), ("a", 2)], False, False),  # valori mescolati
        ([(1,), (1,)], [(1,)], False, False),  # DISTINCT mancante o di troppo
        ([(1.0,)], [(1,)], False, True),
        ([(0.1 + 0.2,)], [(0.3,)], False, True),
        ([(1,)], [("1",)], False, False),
        ([(None,)], [(0,)], False, False),
        ([], [], False, True),
        ([], [(1,)], False, False),
        ([(1,)], [(1, 2)], False, False),
    ],
)
def test_same_result(gold, other, ordered, expected):
    assert same_result(gold, other, ordered) is expected
    assert same_result(other, gold, ordered) is expected


def test_fingerprint_groups_equal_results():
    rows = [(1, "a"), (2, "b")]
    assert fingerprint(rows) == fingerprint([("b", 2), ("a", 1)])
    assert fingerprint(rows) != fingerprint([("a", 2), ("b", 1)])
    assert fingerprint(rows, ordered=True) != fingerprint(rows[::-1], ordered=True)
    assert fingerprint([(1,), (None,), ("x",)]) == fingerprint([("x",), (1,), (None,)])


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        ("select a from t order by a", True),
        ("select a from t union select b from u order by 1", True),
        ("select a from (select a from t order by a limit 3)", False),
        ("select a from t where x = 'order by'", False),
    ],
)
def test_only_the_final_order_counts(sql, expected):
    assert is_ordered(sql) is expected
