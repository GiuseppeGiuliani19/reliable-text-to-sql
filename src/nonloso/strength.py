"""Il giudice severo è severo quanto basta? E non troppo?

Si prendono query di riferimento e se ne fanno due copie: una con un errore tipico (un filtro perso,
massimo al posto di minimo...), che va respinta, e una scritta in modo diverso ma equivalente, che
va accettata. Si usano solo i database di train.
"""

import random
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict

import sqlglot
from sqlglot import expressions as exp

from .data import Question
from .instances import instances
from .judge import judge
from .pipeline import JUDGING, N_JUDGING, prepare_databases

OPPOSITE = {
    exp.GT: exp.LT, exp.LT: exp.GT, exp.GTE: exp.LT, exp.LTE: exp.GT, exp.EQ: exp.NEQ,
    exp.Max: exp.Min, exp.Min: exp.Max, exp.Avg: exp.Sum, exp.Sum: exp.Avg,
}  # fmt: skip
NEARLY = {exp.GT: exp.GTE, exp.GTE: exp.GT, exp.LT: exp.LTE, exp.LTE: exp.LT}


def _replace(node: exp.Expression, table: dict) -> None:
    node.replace(table[type(node)](**{k: v for k, v in node.args.items() if v is not None}))


def _swap(table: dict, kinds: tuple):
    def change(tree: exp.Expression, rng: random.Random) -> bool:
        nodes = [node for node in tree.find_all(*kinds) if type(node) in table]
        nodes = [n for n in nodes if not (isinstance(n, exp.EQ) and n.find_ancestor(exp.Join))]
        if nodes:
            _replace(rng.choice(nodes), table)
        return bool(nodes)

    return change


def _lose_condition(tree, rng) -> bool:
    wheres = list(tree.find_all(exp.Where))
    if not wheres:
        return False
    where = rng.choice(wheres)
    if isinstance(where.this, exp.And | exp.Or):
        where.this.replace(rng.choice([where.this.left, where.this.right]).copy())
    else:
        where.pop()
    return True


def _swap_and_or(tree, rng) -> bool:
    nodes = [n for n in tree.find_all(exp.And, exp.Or) if n.find_ancestor(exp.Where, exp.Having)]
    if not nodes:
        return False
    node = rng.choice(nodes)
    kind = exp.Or if isinstance(node, exp.And) else exp.And
    node.replace(kind(this=node.left.copy(), expression=node.right.copy()))
    return True


def _flip_order(tree, rng) -> bool:
    nodes = list(tree.find_all(exp.Ordered))
    if nodes:
        node = rng.choice(nodes)
        node.set("desc", not node.args.get("desc"))
    return bool(nodes)


def _lose_group(tree, rng) -> bool:
    nodes = list(tree.find_all(exp.Having))
    if nodes:
        rng.choice(nodes).pop()
    return bool(nodes)


ERRORS = {
    "confronto invertito": _swap(OPPOSITE, (exp.GT, exp.LT, exp.GTE, exp.LTE, exp.EQ)),
    "maggiore invece di maggiore o uguale": _swap(NEARLY, tuple(NEARLY)),
    "funzione scambiata": _swap(OPPOSITE, (exp.Max, exp.Min, exp.Avg, exp.Sum)),
    "condizione persa": _lose_condition,
    "e scambiato con o": _swap_and_or,
    "ordine invertito": _flip_order,
    "filtro sui gruppi perso": _lose_group,
}


def _rewrite(tree: exp.Expression) -> str:
    """Stesso significato, testo diverso."""
    for node in list(tree.find_all(exp.And)):
        node.replace(exp.And(this=node.right.copy(), expression=node.left.copy()))
    for node in list(tree.find_all(exp.Count)):
        if isinstance(node.this, exp.Star):
            node.set("this", exp.Literal.number(1))
    if tree.args.get("order") is None:
        return f"select * from ({tree.sql('sqlite')})"
    return tree.sql("sqlite")


def _examine(question: Question) -> list[dict]:
    try:
        tree = sqlglot.parse_one(question.gold, read="sqlite")
    except sqlglot.errors.SqlglotError:
        return []
    altered = instances(question.path, JUDGING, N_JUDGING)
    variants = [("equivalente", _rewrite(tree.copy()))]
    for name, change in ERRORS.items():
        copy = tree.copy()
        if change(copy, random.Random(f"{question.id}-{name}")):
            variants.append((name, copy.sql("sqlite")))
    return [
        {"kind": name, "gold": question.gold, "sql": sql}
        | asdict(judge(sql, question.gold, question.path, altered))
        for name, sql in variants
    ]


def measure(questions: list[Question], workers: int = 4) -> tuple[dict, list[dict]]:
    """Per ogni tipo di variante, quante ne accettano il giudice semplice e quello severo."""
    with ProcessPoolExecutor(workers) as pool:
        prepare_databases(questions, pool)
        records = [r for found in pool.map(_examine, questions, chunksize=8) for r in found]
    groups = defaultdict(list)
    for record in records:
        groups[record["kind"]].append(record)
    summary = {
        kind: {
            "n": len(found),
            "simple": sum(r["simple"] for r in found) / len(found),
            "strict": sum(r["strict"] for r in found) / len(found),
        }
        for kind, found in groups.items()
    }
    return summary, records
