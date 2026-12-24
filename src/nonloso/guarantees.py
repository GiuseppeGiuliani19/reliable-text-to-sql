"""Soglie di confidenza con un errore massimo garantito tra le risposte date.

Una risposta si dà se la confidenza è almeno la soglia. Il rischio è la quota di risposte sbagliate
tra quelle date in un database, in media sui database in cui il sistema risponde. "Non supera alfa"
equivale a dire che `quota - alfa`, contata zero dove il sistema tace, ha media non positiva: è una
media semplice, quindi si può verificare con un test.

Le soglie si provano in un ordine deciso prima, su altri dati, e ci si ferma alla prima che non
passa. Così la probabilità di accettarne una sbagliata resta `delta` anche provandone molte.
"""

from dataclasses import dataclass

import numpy as np
from scipy.stats import binom

N_BETS = 40


@dataclass(frozen=True)
class Scores:
    """Le domande di un database: confidenza del sistema e se la risposta era sbagliata."""

    confidence: np.ndarray
    wrong: np.ndarray


def excess(scores: Scores, thresholds: np.ndarray, alpha: float) -> np.ndarray:
    """Per ogni soglia, quota di risposte sbagliate meno alfa; zero se non c'è nessuna risposta."""
    answered = scores.confidence[:, None] >= thresholds
    given = answered.sum(axis=0)
    errors = (answered * scores.wrong[:, None]).sum(axis=0)
    return np.where(given > 0, errors / np.maximum(given, 1) - alpha, 0.0)


def log_capital(values: np.ndarray, alpha: float) -> np.ndarray:
    """Logaritmo del capitale di chi scommette che la media di ogni colonna sia negativa.

    `values` sta tra -alfa e 1-alfa. Se la media non è negativa il capitale cresce oltre 1/delta con
    probabilità al massimo delta. Si gioca in parallelo con molte puntate fisse e si fa la media:
    non serve indovinare la puntata e l'ordine delle righe non conta.
    """
    bets = np.linspace(0, 1, N_BETS + 1)[1:] * 0.99 / (1 - alpha)
    growth = np.log1p(-bets[:, None, None] * values[None]).sum(axis=1)
    top = growth.max(axis=0)
    return top + np.log(np.exp(growth - top).mean(axis=0))


def passes_by_database(databases: list[Scores], thresholds, alpha, delta) -> np.ndarray:
    """G2: ogni database conta come una sola osservazione."""
    values = np.array([excess(scores, thresholds, alpha) for scores in databases])
    return log_capital(values, alpha) >= np.log(1 / delta)


def passes_by_question(databases: list[Scores], thresholds, alpha, delta) -> np.ndarray:
    """G1: tutte le domande insieme, come se fossero indipendenti."""
    confidence = np.concatenate([scores.confidence for scores in databases])
    wrong = np.concatenate([scores.wrong for scores in databases])
    answered = confidence[:, None] >= thresholds
    errors = (answered * wrong[:, None]).sum(axis=0)
    return binom.cdf(errors, answered.sum(axis=0), alpha) <= delta


def passes_empirically(databases: list[Scores], thresholds, alpha, delta=None) -> np.ndarray:
    """G0: nessun margine, basta che sui dati di calibrazione l'errore rispetti alfa."""
    return np.mean([excess(scores, thresholds, alpha) for scores in databases], axis=0) <= 0


def in_order(passed: np.ndarray, start: int) -> int | None:
    """Indice dell'ultima soglia accettata partendo da `start` e scendendo, o None."""
    accepted = None
    for i in range(start, -1, -1):
        if not passed[i]:
            break
        accepted = i
    return accepted


def lowest(passed: np.ndarray, start: int | None = None) -> int | None:
    """La soglia più bassa che passa, senza un ordine: è ciò che si fa quando non si garantisce."""
    return int(np.argmax(passed)) if passed.any() else None


def starting_point(databases: list[Scores], thresholds, alpha) -> int:
    """Da quale soglia cominciare, decisa su dati diversi da quelli di calibrazione."""
    values = np.array([excess(scores, thresholds, alpha) for scores in databases])
    return int(np.argmax(log_capital(values, alpha)))


def risk_and_coverage(databases: list[Scores], thresholds, by_question=False):
    """Errore tra le risposte date e quota di domande con risposta, per ogni soglia.

    Di norma ogni database conta uno. Con `by_question` conta uno ogni domanda.
    """
    given = [scores.confidence[:, None] >= thresholds for scores in databases]
    answers = np.array([g.sum(axis=0) for g in given])
    errors = np.array(
        [(g * s.wrong[:, None]).sum(axis=0) for g, s in zip(given, databases, strict=True)]
    )
    sizes = np.array([len(scores.wrong) for scores in databases])
    if by_question:
        return errors.sum(axis=0) / np.maximum(answers.sum(axis=0), 1), answers.sum(
            axis=0
        ) / sizes.sum()
    shares = errors / np.maximum(answers, 1)
    risk = shares.sum(axis=0) / np.maximum((answers > 0).sum(axis=0), 1)
    return risk, (answers / sizes[:, None]).mean(axis=0)


GUARANTEES = {
    "G0": (passes_empirically, lowest),
    "G1": (passes_by_question, in_order),
    "G2": (passes_by_database, in_order),
}


def choose(name: str, databases: list[Scores], thresholds, alpha, delta, start: int) -> int | None:
    passes, select = GUARANTEES[name]
    return select(passes(databases, thresholds, alpha, delta), start)


class OwnDatabase:
    """G3: la soglia per un solo database, aggiornata a ogni risposta controllata dall'utente.

    Vale in qualunque momento ci si fermi. Per ogni soglia servono tutte le risposte con confidenza
    da lì in su: controllarne solo alcune, per esempio le più facili, falsa la garanzia.
    """

    def __init__(self, thresholds: np.ndarray, alpha: float, delta: float, start: int):
        self.thresholds, self.alpha, self.delta, self.start = thresholds, alpha, delta, start
        self.bets = np.linspace(0, 1, N_BETS + 1)[1:] * 0.99 / (1 - alpha)
        self.growth = np.zeros((N_BETS, len(thresholds)))
        self.reached = np.zeros(len(thresholds), dtype=bool)
        self.checked = 0

    def add(self, confidence: float, wrong: bool) -> None:
        answered = confidence >= self.thresholds
        self.growth += np.log1p(-self.bets[:, None] * (answered * (wrong - self.alpha)))
        self.checked += 1
        self.reached |= self.log_capital() >= np.log(1 / self.delta)

    def log_capital(self) -> np.ndarray:
        top = self.growth.max(axis=0)
        return top + np.log(np.exp(self.growth - top).mean(axis=0))

    @property
    def threshold(self) -> float | None:
        accepted = in_order(self.reached, self.start)
        return None if accepted is None else float(self.thresholds[accepted])
