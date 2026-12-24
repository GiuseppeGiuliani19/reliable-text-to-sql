"""Il percorso di una domanda, nella forma che l'app sa mostrare: uguale per le prove e dal vivo."""

import math

from .analysis import SECOND_LOOK
from .confidence import Confidence
from .sandbox import QueryRefused, run

SHOWN_ROWS = 8
FAMILIES = {
    "accordo": (
        "agreement", "agreement_altered", "margin", "entropy", "same_text", "greedy_agrees",
        "failed",
    ),
    "sicurezza": ("logprob_mean", "logprob_sum", "logprob_min"),
    "rilettura": (SECOND_LOOK,),
    "forma": ("tables", "conditions", "nested", "grouped", "log_columns"),
    "risultato": ("empty", "log_rows"),
    "esempi": ("similarity",),
}  # fmt: skip


def effects(confidence: Confidence, signals: dict[str, float]) -> dict[str, float]:
    """Quanto ogni famiglia di indizi alza o abbassa la fiducia, rispetto a una query media."""
    single = dict(zip(confidence.names, confidence.contributions(signals), strict=True))
    return {
        family: round(float(sum(single[name] for name in names if name in single)), 3)
        for family, names in FAMILIES.items()
    }


def _cell(value):
    if isinstance(value, bytes):
        return f"({len(value)} byte)"
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value[:200] if isinstance(value, str) else value


def table(path, sql: str) -> dict:
    """Le prime righe del risultato, o il motivo per cui la query non funziona."""
    try:
        result = run(path, sql)
    except QueryRefused as refused:
        return {"error": str(refused)}
    rows = [[_cell(value) for value in row] for row in result.rows[:SHOWN_ROWS]]
    return {"columns": list(result.columns), "rows": rows, "total": len(result.rows)}
