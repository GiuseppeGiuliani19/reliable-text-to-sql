"""Due query danno lo stesso risultato?

Regole di Spider: conta il contenuto e non il nome delle colonne; l'ordine delle colonne non conta;
l'ordine delle righe conta solo se la query di riferimento ha un ORDER BY.
"""

from collections import Counter
from itertools import permutations

import sqlglot
from sqlglot import expressions as exp

MAX_PERMUTED_COLUMNS = 7


def _normal(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, float):
        return int(value) if value.is_integer() else float(f"{value:.6g}")
    return value


def normalise(rows) -> list[tuple]:
    return [tuple(_normal(value) for value in row) for row in rows]


def _key(value) -> tuple[str, str]:
    kind = "n" if isinstance(value, int | float) else type(value).__name__
    return kind, repr(value)


def fingerprint(rows, ordered: bool = False) -> tuple:
    """Impronta uguale per risultati uguali a meno dell'ordine di righe e, in parte, di colonne.

    Le colonne si ordinano per contenuto: basta a raggruppare i tentativi di uno stesso modello.
    """
    rows = normalise(rows)
    if not rows:
        return ()
    columns = list(zip(*rows, strict=True))
    order = sorted(range(len(columns)), key=lambda i: sorted(map(_key, columns[i])))
    arranged = [tuple(_key(row[i]) for i in order) for row in rows]
    return tuple(arranged) if ordered else tuple(sorted(arranged))


def same_result(gold, other, ordered: bool) -> bool:
    gold, other = normalise(gold), normalise(other)
    if len(gold) != len(other):
        return False
    if not gold:
        return True
    width = len(gold[0])
    if width != len(other[0]):
        return False

    def equal(rows) -> bool:
        return rows == gold if ordered else Counter(rows) == target

    target = Counter(gold)
    if equal(other):
        return True
    if width == 1 or width > MAX_PERMUTED_COLUMNS:
        return False
    # Una colonna può corrispondere solo a una con gli stessi valori: restano poche prove.
    gold_columns = [Counter(column) for column in zip(*gold, strict=True)]
    other_columns = [Counter(column) for column in zip(*other, strict=True)]
    options = [{j for j in range(width) if other_columns[j] == column} for column in gold_columns]
    return any(
        equal([tuple(row[j] for j in order) for row in other])
        for order in permutations(range(width))
        if all(j in options[i] for i, j in enumerate(order))
    )


def is_ordered(sql: str) -> bool:
    """La query chiede un ordine per il risultato finale? Un ORDER BY interno non conta."""
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except sqlglot.errors.SqlglotError:
        return "order by" in sql.lower()
    return isinstance(tree, exp.Query) and tree.args.get("order") is not None
