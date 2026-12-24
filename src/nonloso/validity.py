"""Le garanzie mantengono la promessa? Si finge migliaia di volte di doverle calibrare.

I database dell'arena fanno da popolazione, di cui l'errore vero è noto. A ogni prova se ne
estraggono n, si sceglie la soglia come farebbe chi mette in uso il sistema, e si guarda se
l'errore vero di quella soglia supera davvero il massimo promesso.
"""

from dataclasses import dataclass

import numpy as np
from scipy.stats import binom

from .guarantees import N_BETS, Scores, excess, in_order, lowest, risk_and_coverage


@dataclass(frozen=True)
class Validity:
    broken: float  # quota di prove in cui l'errore vero supera alfa
    broken_by_question: float  # lo stesso, contando uguale ogni domanda invece di ogni database
    answers: float  # quota media di domande con risposta; zero quando non si garantisce nulla
    silent: float  # quota di prove in cui nessuna soglia passa


def simulate(
    databases: list[Scores],
    thresholds: np.ndarray,
    start: int,
    alpha: float,
    delta: float,
    n: int,
    repetitions: int = 2000,
    seed: int = 0,
) -> dict[str, Validity]:
    rng = np.random.default_rng(seed)
    draws = rng.multinomial(n, np.full(len(databases), 1 / len(databases)), size=repetitions)
    values = np.array([excess(scores, thresholds, alpha) for scores in databases])
    given = [scores.confidence[:, None] >= thresholds for scores in databases]
    answers = draws @ np.array([g.sum(axis=0) for g in given])
    errors = draws @ np.array(
        [(g * s.wrong[:, None]).sum(axis=0) for g, s in zip(given, databases, strict=True)]
    )
    bets = np.linspace(0, 1, N_BETS + 1)[1:] * 0.99 / (1 - alpha)
    growth = np.stack([draws @ np.log1p(-bet * values) for bet in bets])
    top = growth.max(axis=0)
    capital = top + np.log(np.exp(growth - top).mean(axis=0))
    passed = {
        "G0": (draws @ values <= 0, lowest),
        "G1": (binom.cdf(errors, answers, alpha) <= delta, in_order),
        "G2": (capital >= np.log(1 / delta), in_order),
    }
    risk, coverage = risk_and_coverage(databases, thresholds)
    pooled, _ = risk_and_coverage(databases, thresholds, by_question=True)
    outcome = {}
    for name, (table, select) in passed.items():
        chosen = [select(row, start) for row in table]
        picked = np.array([i for i in chosen if i is not None], dtype=int)
        outcome[name] = Validity(
            broken=float((risk[picked] > alpha).sum() / repetitions),
            broken_by_question=float((pooled[picked] > alpha).sum() / repetitions),
            answers=float(coverage[picked].sum() / repetitions),
            silent=1 - len(picked) / repetitions,
        )
    return outcome
