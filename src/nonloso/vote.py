"""Dai tentativi dell'LLM a una sola query, con gli indizi per capire se fidarsi.

Qui non si guarda mai la risposta giusta: tutto si può calcolare anche sul database di un utente.
"""

import math
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import sqlglot
from sqlglot import expressions as exp

from .compare import fingerprint, is_ordered
from .sandbox import QueryRefused, Result, run

# Su una versione alterata, dati simili a quelli veri: se la query è lenta lì, non serve insistere.
INSTANCE_SECONDS = 2.0
REFUSED = "rifiutata"


@dataclass(frozen=True)
class Attempt:
    sql: str
    logprobs: tuple[float, ...]
    greedy: bool


@dataclass(frozen=True)
class Group:
    """Tentativi che danno gli stessi risultati."""

    members: tuple[int, ...]
    representative: int


@dataclass(frozen=True)
class Vote:
    attempts: tuple[Attempt, ...]
    groups: tuple[Group, ...]  # dal più votato; vuoto se nessun tentativo funziona
    agreement: float  # quota di tentativi col risultato della query scelta, sui dati veri
    result: Result | None

    @property
    def chosen(self) -> Attempt | None:
        return self.attempts[self.groups[0].representative] if self.groups else None


def behaviour(sql: str, path: Path, altered: list[Path]) -> tuple | None:
    """Cosa restituisce una query sui dati veri e su ogni versione alterata. None se non funziona."""
    ordered = is_ordered(sql)
    try:
        prints = [fingerprint(run(path, sql).rows, ordered)]
    except QueryRefused:
        return None
    for instance in altered:
        try:
            prints.append(fingerprint(run(instance, sql, INSTANCE_SECONDS).rows, ordered))
        except QueryRefused:
            prints.append(REFUSED)
    return (ordered, *prints)


def _mean(logprobs: tuple[float, ...]) -> float:
    return sum(logprobs) / max(len(logprobs), 1)


def vote(attempts: list[Attempt], path: Path, altered: list[Path]) -> Vote:
    """Vince il risultato ottenuto da più tentativi; a parità, quello di cui l'LLM è più sicuro."""
    seen = {sql: behaviour(sql, path, altered) for sql in {a.sql for a in attempts}}
    members: dict[tuple, list[int]] = {}
    for i, attempt in enumerate(attempts):
        if seen[attempt.sql] is not None:
            members.setdefault(seen[attempt.sql], []).append(i)

    def confidence(i: int) -> tuple[bool, float]:
        return attempts[i].greedy, _mean(attempts[i].logprobs)

    groups = sorted(
        (Group(tuple(ids), max(ids, key=confidence)) for ids in members.values()),
        key=lambda g: (len(g.members), max(_mean(attempts[i].logprobs) for i in g.members)),
        reverse=True,
    )
    if not groups:
        return Vote(tuple(attempts), (), 0.0, None)
    sql = attempts[groups[0].representative].sql
    same = sum(s is not None and s[:2] == seen[sql][:2] for a in attempts for s in [seen[a.sql]])
    return Vote(tuple(attempts), tuple(groups), same / len(attempts), run(path, sql))


def _structure(sql: str) -> dict[str, float]:
    try:
        tree = sqlglot.parse_one(sql, read="sqlite")
    except sqlglot.errors.SqlglotError:
        return {"tables": 0.0, "conditions": 0.0, "nested": 0.0, "grouped": 0.0}
    return {
        "tables": float(len(list(tree.find_all(exp.Table)))),
        "conditions": float(len(list(tree.find_all(exp.Predicate)))),
        "nested": float(len(list(tree.find_all(exp.Select))) - 1),
        "grouped": float(tree.find(exp.Group) is not None),
    }


def signals(result: Vote, n_columns: int, similarity: float) -> dict[str, float]:
    """Gli indizi sulla query scelta. Il giudizio dell'LLM si aggiunge dopo, perché serve la GPU."""
    total = len(result.attempts)
    sizes = [len(group.members) for group in result.groups]
    shares = [size / total for size in sizes]
    failed = 1 - sum(shares)
    chosen = result.chosen
    rows = result.result.rows
    empty = not rows or all(value is None for row in rows for value in row)
    return {
        "logprob_mean": _mean(chosen.logprobs),
        "logprob_sum": sum(chosen.logprobs),
        "logprob_min": min(chosen.logprobs),
        "agreement": result.agreement,
        "agreement_altered": shares[0],
        "margin": shares[0] - (shares[1] if len(shares) > 1 else 0.0),
        "entropy": -sum(p * math.log(p) for p in [*shares, failed] if p > 0),
        "failed": failed,
        "greedy_agrees": float(any(result.attempts[i].greedy for i in result.groups[0].members)),
        "same_text": Counter(a.sql for a in result.attempts)[chosen.sql] / total,
        "empty": float(empty),
        "log_rows": math.log1p(len(rows)),
        "log_columns": math.log(n_columns),
        "similarity": similarity,
        **_structure(chosen.sql),
    }
