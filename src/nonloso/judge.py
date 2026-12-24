"""La query è giusta? Confronto con quella di riferimento, sui dati veri e sulle versioni alterate."""

from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import sqlglot
from sqlglot import expressions as exp

from .compare import is_ordered, same_result
from .instances import Seeds
from .sandbox import QueryRefused, run
from .schema import read_schema

GOLD_SECONDS = 30.0  # la query di riferimento è fidata, e ha diritto a più tempo


@dataclass(frozen=True)
class Verdict:
    simple: bool  # stesso risultato sui dati veri
    strict: bool  # e anche su ogni versione alterata


def _text(value: str) -> str | None:
    return value.replace("%", "") or None  # il filtro "%Roma%" cerca Roma


def _value(node: exp.Expression):
    if isinstance(node, exp.Neg):
        value = _value(node.this)
        return -value if isinstance(value, int | float) else None
    if isinstance(node, exp.Column) and not node.table and node.this.args.get("quoted"):
        return _text(node.name)  # SQLite legge "Roma" come testo se nessuna colonna ha quel nome
    if not isinstance(node, exp.Literal):
        return None
    if node.is_string:
        return _text(node.this)
    return float(node.this) if "." in node.this else int(node.this)


def seeds_from(golds: list[str], path: Path) -> Seeds:
    """I valori con cui le query di riferimento confrontano ogni colonna, e i loro vicini."""
    schema = {t.name.lower(): {c.name.lower() for c in t.columns} for t in read_schema(path).tables}
    known = set().union(*schema.values())
    found: dict[tuple[str, str], set] = defaultdict(set)
    for gold in golds:
        try:
            tree = sqlglot.parse_one(gold, read="sqlite")
        except sqlglot.errors.SqlglotError:
            continue
        alias = {t.alias_or_name.lower(): t.name.lower() for t in tree.find_all(exp.Table)}
        for node in tree.find_all(exp.Predicate):
            sides = [side for side in node.iter_expressions()]
            columns = [
                side
                for side in sides
                if isinstance(side, exp.Column) and side.name.lower() in known
            ]
            values = [v for side in sides if side not in columns for v in [_value(side)]]
            for column in columns:
                named = alias.get(column.table.lower())
                tables = [named] if named else set(alias.values())
                for table in tables:
                    if column.name.lower() in schema.get(table, ()):
                        found[table, column.name.lower()].update(v for v in values if v is not None)
    return {
        key: sorted({w for v in values for w in _neighbours(v)}, key=repr)
        for key, values in found.items()
        if values
    }


def _neighbours(value) -> tuple:
    return (value,) if isinstance(value, str) else (value - 1, value, value + 1)


@lru_cache(maxsize=256)
def _expected(gold: str, path: Path) -> tuple[tuple, ...] | None:
    """Il risultato del riferimento. Si ricorda, perché serve a giudicare più query."""
    try:
        return run(path, gold, GOLD_SECONDS, max_rows=1_000_000).rows
    except QueryRefused:
        return None


def judge(sql: str | None, gold: str, path: Path, altered: list[Path]) -> Verdict:
    if _expected(gold, path) is None:
        raise ValueError(f"La query di riferimento non funziona su {path.stem}: {gold}")
    if sql is None or not _agrees(sql, gold, path):
        return Verdict(False, False)
    return Verdict(True, all(_agrees(sql, gold, instance) for instance in altered))


def _agrees(sql: str, gold: str, path: Path) -> bool:
    expected = _expected(gold, path)
    if expected is None:
        return True  # su una versione alterata, un riferimento che non funziona non smentisce
    try:
        return same_result(expected, run(path, sql).rows, is_ordered(gold))
    except QueryRefused:
        return False
