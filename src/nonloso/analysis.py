"""Le risposte alle domande di tesi, a partire dai file prodotti da `study`. Non serve la GPU."""

from collections import defaultdict
from dataclasses import asdict, dataclass
from functools import reduce

import numpy as np
from scipy.optimize import minimize
from scipy.stats import betabinom, rankdata

from .confidence import NEVER, Confidence, fit, out_of_fold, threshold_grid
from .guarantees import (
    N_BETS,
    OwnDatabase,
    Scores,
    choose,
    excess,
    risk_and_coverage,
    starting_point,
)
from .validity import simulate

ALPHAS = (0.05, 0.10, 0.15, 0.20, 0.25, 0.30)
DELTA = 0.10
SIZES = (10, 20, 30, 40, 50, 60)
MAIN_SIZE = 40
MAX_CHECKED = 300
# Indizi che vengono dalle versioni alterate, e quello che costa una seconda lettura dell'LLM.
ALTERED_SIGNALS = {"agreement_altered", "margin", "entropy", "greedy_agrees"}
SECOND_LOOK = "second_look"


@dataclass(frozen=True)
class Case:
    """Una domanda già risolta e giudicata."""

    id: str
    database: str
    signals: dict[str, float] | None  # None se nessun tentativo funziona
    simple: bool
    strict: bool


def cases_from(evaluated: dict[str, dict], looks: dict[str, dict]) -> list[Case]:
    cases = []
    for record in evaluated.values():
        signals = record["signals"]
        if signals is not None:
            signals = signals | {SECOND_LOOK: looks[record["id"]]["yes"]}
        cases.append(Case(record["id"], record["database"], signals, **record["verdict"]))
    return cases


def by_database(cases: list[Case], confidence: np.ndarray, judge: str) -> list[Scores]:
    rows = defaultdict(list)
    for i, case in enumerate(cases):
        rows[case.database].append(i)
    wrong = np.array([not getattr(case, judge) for case in cases], dtype=int)
    return [Scores(confidence[ids], wrong[ids]) for _, ids in sorted(rows.items())]


def interval(values: np.ndarray, databases: list[str], repetitions=2000, seed=0) -> dict:
    """Media sulle domande con intervallo al 95%, ricampionando i database."""
    _, codes = np.unique(databases, return_inverse=True)
    sums, sizes = np.bincount(codes, weights=values), np.bincount(codes)
    draws = np.random.default_rng(seed).integers(0, len(sizes), (repetitions, len(sizes)))
    means = sums[draws].sum(axis=1) / sizes[draws].sum(axis=1)
    low, high = np.quantile(means, [0.025, 0.975])
    return {"mean": float(np.mean(values)), "low": float(low), "high": float(high)}


def auroc(scores: np.ndarray, right: np.ndarray) -> float:
    """Probabilità che una risposta giusta abbia più confidenza di una sbagliata."""
    n = int(right.sum())
    if n in (0, len(right)):
        return float("nan")
    ranks = rankdata(scores)[right.astype(bool)].sum()
    return float((ranks - n * (n + 1) / 2) / (n * (len(right) - n)))


def auroc_intervals(columns: dict[str, np.ndarray], right, databases, repetitions=500) -> dict:
    names, codes = np.unique(databases, return_inverse=True)
    members = [np.flatnonzero(codes == i) for i in range(len(names))]
    rng, samples = np.random.default_rng(0), defaultdict(list)
    for _ in range(repetitions):
        ids = np.concatenate([members[i] for i in rng.integers(0, len(names), len(names))])
        for name, scores in columns.items():
            samples[name].append(auroc(scores[ids], right[ids]))
    result = {}
    for name, scores in columns.items():
        low, high = np.nanquantile(samples[name], [0.025, 0.975])
        result[name] = {"auroc": auroc(scores, right), "low": float(low), "high": float(high)}
    return {"signals": result, "samples": {name: np.array(s) for name, s in samples.items()}}


def configurations(evaluated: dict[str, dict[str, dict]], controls: set[str] = frozenset()) -> dict:
    """D1: cosa migliora il modello, sui database dedicati alla scelta.

    I `controls` servono al confronto e non si possono scegliere.
    """
    rows, series = {}, {}
    for setup, records in evaluated.items():
        ordered = [records[key] for key in sorted(records)]
        databases = [record["database"] for record in ordered]
        rows[setup] = {}
        for way, field in (("greedy", "greedy_verdict"), ("vote", "verdict")):
            for judge in ("simple", "strict"):
                values = np.array([record[field][judge] for record in ordered], dtype=float)
                rows[setup][f"{way}_{judge}"] = interval(values, databases)
                series[setup, way, judge] = values
        rows[setup]["vote_gain"] = interval(
            series[setup, "vote", "strict"] - series[setup, "greedy", "strict"], databases
        )
        if setup != next(iter(evaluated)):
            first = next(iter(evaluated))
            rows[setup]["gain"] = interval(
                series[setup, "vote", "strict"] - series[first, "vote", "strict"], databases
            )
    candidates = [setup for setup in rows if setup not in controls]
    chosen = max(candidates, key=lambda setup: rows[setup]["vote_strict"]["mean"])
    return {"chosen": chosen, "setups": rows}


@dataclass(frozen=True)
class System:
    """Tutto ciò che si decide prima di guardare l'arena."""

    confidence: Confidence
    thresholds: np.ndarray
    train: list[Case]
    train_confidence: np.ndarray  # di ogni domanda, senza il suo database nella stima

    def start(self, alpha: float, judge: str = "strict") -> int:
        databases = by_database(self.train, self.train_confidence, judge)
        return starting_point(databases, self.thresholds, alpha)


def _estimate(cases: list[Case], names=None) -> tuple[Confidence, np.ndarray]:
    usable = [case for case in cases if case.signals is not None]
    signals = [case.signals for case in usable]
    right = np.array([case.strict for case in usable])
    databases = [case.database for case in usable]
    held_out = iter(out_of_fold(signals, right, databases, names))
    confidence = np.array([next(held_out) if c.signals is not None else NEVER for c in cases])
    return fit(signals, right, databases, names), confidence


def build(train: list[Case]) -> System:
    model, confidence = _estimate(train)
    return System(model, threshold_grid(confidence[confidence > NEVER]), train, confidence)


def error_signals(system: System, arena: list[Case]) -> dict:
    """D2: quali indizi distinguono le risposte giuste da quelle sbagliate."""
    usable = [case for case in arena if case.signals is not None]
    train = [case for case in system.train if case.signals is not None]
    right = np.array([case.strict for case in usable])
    train_right = np.array([case.strict for case in train])
    columns, direction = {}, {}
    for name in system.confidence.names:
        # Il verso di ogni indizio (più è alto, meglio è?) si decide su train.
        above = auroc(np.array([case.signals[name] for case in train]), train_right)
        direction[name] = 1 if above >= 0.5 else -1
        columns[name] = direction[name] * np.array([case.signals[name] for case in usable])
    everything = set(system.confidence.names)
    for label, removed in {
        "tutti insieme": set(),
        "tutti senza dati alterati": ALTERED_SIGNALS,
        "tutti senza seconda lettura": {SECOND_LOOK},
    }.items():
        model, _ = _estimate(system.train, tuple(sorted(everything - removed)))
        columns[label] = np.array([model(case.signals) for case in usable])
    found = auroc_intervals(columns, right, [case.database for case in usable])
    samples = found.pop("samples")

    def difference(a: str, b: str) -> dict:
        low, high = np.nanquantile(samples[a] - samples[b], [0.025, 0.975])
        mean = found["signals"][a]["auroc"] - found["signals"][b]["auroc"]
        return {"mean": mean, "low": float(low), "high": float(high)}

    return found | {
        "direction": direction,
        "differences": {
            "accordo sui dati alterati - probabilità dei token": difference(
                "agreement_altered", "logprob_mean"
            ),
            "accordo sui dati alterati - accordo sui dati veri": difference(
                "agreement_altered", "agreement"
            ),
            # Aggiunte dopo i risultati: il verdetto non le usa.
            "accordo sui dati alterati - probabilità dell'intera query": difference(
                "agreement_altered", "logprob_sum"
            ),
            "accordo sui dati alterati - numero di condizioni": difference(
                "agreement_altered", "conditions"
            ),
            "tutti insieme - senza dati alterati": difference(
                "tutti insieme", "tutti senza dati alterati"
            ),
            "tutti insieme - senza seconda lettura": difference(
                "tutti insieme", "tutti senza seconda lettura"
            ),
        },
        "weights": dict(
            zip(system.confidence.names, system.confidence.weights.tolist(), strict=True)
        ),
    }


def guarantees(system: System, databases: list[Scores], judge: str, repetitions=2000) -> dict:
    """D3: quante volte ogni garanzia viene meno, e quante risposte costa."""
    by_alpha = {
        str(alpha): {
            name: asdict(found)
            for name, found in simulate(
                databases, system.thresholds, system.start(alpha, judge), alpha, DELTA, MAIN_SIZE,
                repetitions,
            ).items()
        }
        for alpha in ALPHAS
    }  # fmt: skip
    by_size = {
        str(alpha): {
            str(n): {
                name: asdict(found)
                for name, found in simulate(
                    databases, system.thresholds, system.start(alpha, judge), alpha, DELTA, n,
                    repetitions,
                ).items()
            }
            for n in SIZES
        }
        for alpha in (0.10, 0.15, 0.20)
    }  # fmt: skip
    return {
        "trials": repetitions, "databases": MAIN_SIZE, "by_alpha": by_alpha, "by_size": by_size,
    }  # fmt: skip


def certificate(system: System, databases: list[Scores], alpha: float, judge="strict") -> dict:
    """La soglia che si metterebbe in uso davvero, calibrata su tutti i database dell'arena."""
    start = system.start(alpha, judge)
    chosen = choose("G2", databases, system.thresholds, alpha, DELTA, start)
    if chosen is None:
        return {"alpha": alpha, "threshold": None}
    risk, coverage = risk_and_coverage(databases, system.thresholds)
    single = np.array([excess(s, system.thresholds, alpha)[chosen] + alpha for s in databases])
    return {
        "alpha": alpha,
        "threshold": float(system.thresholds[chosen]),
        "risk": float(risk[chosen]),
        "coverage": float(coverage[chosen]),
        "databases_above_alpha": float((single > alpha).mean()),
    }


def own_database(system: System, databases: list[Scores], alpha: float, runs=40, seed=0) -> dict:
    """D4: quante risposte deve controllare un utente prima di avere una soglia sua."""
    start, grid = system.start(alpha), system.thresholds
    rows = []
    for d, scores in enumerate(databases):
        rng = np.random.default_rng([seed, d])
        # Prima della certificazione si controllano solo le risposte più sicure, da `start` in su.
        shown = scores.confidence >= grid[start]
        true = float(scores.wrong[shown].mean()) if shown.any() else None
        needed, broken = [], 0
        for _ in range(runs if shown.any() else 0):
            own, wrong = OwnDatabase(grid[start : start + 1], alpha, DELTA, 0), scores.wrong[shown]
            for i in rng.integers(0, len(wrong), MAX_CHECKED):
                own.add(1.0, bool(wrong[i]))
                if own.threshold is not None:
                    needed.append(own.checked)
                    broken += true > alpha
                    break
        rows.append(
            {
                "risk": true,
                "coverage": float(shown.mean()),
                "answers": int(shown.sum()),
                "errors": int(scores.wrong[shown].sum()),
                "certified": len(needed) / runs,
                "checked": float(np.median(needed)) if needed else None,
                "broken": broken / runs,
            }
        )
    reached = [row for row in rows if row["certified"] >= 0.5]
    questions = [row["checked"] / row["coverage"] for row in reached]
    return {
        "alpha": alpha,
        "databases": rows,
        "share_certified": len(reached) / len(rows),
        "median_checked": float(np.median([r["checked"] for r in reached])) if reached else None,
        "median_questions": float(np.median(questions)) if questions else None,
        "worst_broken": max(row["broken"] for row in rows),
        "recheck": recheck(rows, alpha),
    }


def recheck(rows: list[dict], alpha: float, runs=4000, seed=0) -> dict:
    """D4 rifatta senza credere a un database che ha due o tre risposte, tutte giuste.

    `own_database` prende per vero l'errore visto in ogni database, anche se conta poche risposte.
    Qui l'errore vero è incerto: si stima come varia tra tutti i database (beta-binomiale) e si
    ripete la prova su database estratti da quella stima. Aggiunta dopo i risultati.
    """
    answers = np.array([row["answers"] for row in rows])
    errors = np.array([row["errors"] for row in rows])[answers > 0]
    answers = answers[answers > 0]

    def misfit(logs: np.ndarray) -> float:
        return -betabinom.logpmf(errors, answers, *np.exp(logs)).sum()

    bounds = [(-5, 7), (-5, 7)]  # con zero errori la stima migliore sarebbe all'infinito
    fits = [minimize(misfit, x, bounds=bounds) for x in ([-1, 1], [0, 2], [-2, 0])]
    a, b = np.exp(min(fits, key=lambda found: found.fun).x)
    rng = np.random.default_rng(seed)
    risks = rng.beta(a, b, runs)
    values = (rng.random((runs, MAX_CHECKED)) < risks[:, None]) - alpha
    bets = np.linspace(0, 1, N_BETS + 1)[1:] * 0.99 / (1 - alpha)
    # Lo stesso test di `log_capital`, dopo ogni controllo invece che alla fine.
    growth = (np.log1p(-bet * values).cumsum(axis=1) for bet in bets)
    passed = reduce(np.logaddexp, growth) - np.log(N_BETS) >= np.log(1 / DELTA)
    certified = passed.any(axis=1)
    checked = passed.argmax(axis=1)[certified] + 1
    return {
        "mean_risk": float(a / (a + b)),
        "share_certified": float(certified.mean()),
        "within_50": float((checked <= 50).sum() / runs),
        "median_checked": float(np.median(checked)) if certified.any() else None,
        "broken": float((certified & (risks > alpha)).mean()),
    }


def away(system: System, cases: list[Case], certificates: list[dict]) -> dict:
    """D5: cosa succede alle soglie dell'arena su database di un altro tipo."""
    confidence = np.array([system.confidence(case.signals) for case in cases])
    names = [case.database for case in cases]
    right = np.array([case.strict for case in cases])
    usable = confidence > NEVER
    scores = by_database(cases, confidence, "strict")
    rows = []
    for given in certificates:
        if given["threshold"] is None:
            rows.append({"alpha": given["alpha"], "threshold": None})
            continue
        grid = np.array([given["threshold"]])
        risk, coverage = risk_and_coverage(scores, grid)
        answered = [s.wrong[s.confidence >= given["threshold"]] for s in scores]
        shares = np.array([wrong.mean() for wrong in answered if len(wrong)])
        spread = interval(shares, list(range(len(shares)))) if len(shares) else None
        rows.append(
            {
                "alpha": given["alpha"],
                "threshold": given["threshold"],
                "risk": float(risk[0]) if coverage[0] else None,
                "risk_low": spread and spread["low"],
                "risk_high": spread and spread["high"],
                "answers": sum(len(wrong) for wrong in answered),
                "errors": int(sum(wrong.sum() for wrong in answered)),
                "coverage": float(coverage[0]),
                "arena_coverage": given["coverage"],
            }
        )
    return {
        "questions": len(cases),
        "databases": len(set(names)),
        "accuracy": interval(right.astype(float), names),
        "accuracy_simple": interval(np.array([c.simple for c in cases], dtype=float), names),
        "auroc": auroc(confidence[usable], right[usable]),
        "certificates": rows,
    }


def curve(databases: list[Scores], thresholds: np.ndarray) -> list[dict]:
    risk, coverage = risk_and_coverage(databases, thresholds)
    return [
        {"threshold": float(t), "risk": float(r), "coverage": float(c)}
        for t, r, c in zip(thresholds, risk, coverage, strict=True)
    ]
