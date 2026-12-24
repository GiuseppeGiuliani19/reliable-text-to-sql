"""Dai risultati ai verdetti sulle ipotesi, con le regole fissate nella specifica, e alle tabelle."""

import json
from math import sqrt
from pathlib import Path

MAIN_ALPHAS = (0.10, 0.15)
DELTA = 0.10
YES, HALF, NO, OPEN = "Confermata", "Vera a metà", "Smentita", "Non dimostrata"

SETUPS = {
    "schema": "Solo la struttura",
    "schema+valori": "Struttura ed esempi di valori",
    "schema+esempi": "Struttura e domande simili",
    "tutto": "Struttura, valori e domande simili",
    "tutto, esempi a caso": "Struttura, valori e domande a caso",
}
SIGNALS = {
    "tutti insieme": "Tutti gli indizi insieme",
    "tutti senza dati alterati": "Tutti, senza i dati alterati",
    "tutti senza seconda lettura": "Tutti, senza la rilettura",
    "agreement_altered": "Accordo sui dati alterati",
    "agreement": "Accordo sui dati veri",
    "logprob_mean": "Probabilità dei token, media",
    "logprob_sum": "Probabilità dell'intera query",
    "conditions": "Numero di condizioni della query",
    "tables": "Numero di tabelle della query",
    "second_look": "Rilettura del modello",
}
GUARANTEES = {"G0": "Nessuna", "G1": "Per domanda", "G2": "Per database"}
PLACES = {"bird": "BIRD, più difficile", "termite": "Termite, in italiano"}


def number(value: float, digits: int = 1) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def percent(value: float | None) -> str:
    return "–" if value is None else f"{number(100 * value)}%"


def spread(found: dict) -> str:
    return f"{percent(found['mean'])} ({number(100 * found['low'])}–{number(100 * found['high'])})"


def signals_verdict(found: dict) -> str:
    gap = found["differences"]["accordo sui dati alterati - probabilità dei token"]
    return YES if gap["low"] > 0 else NO if gap["high"] < 0 else OPEN


def guarantees_verdict(found: dict) -> str:
    limit = DELTA + 2 * sqrt(DELTA * (1 - DELTA) / found["trials"])
    rows = [found["by_alpha"][str(alpha)] for alpha in MAIN_ALPHAS]
    fails = any(row["G1"]["broken"] > limit for row in rows)
    holds = all(row["G2"]["broken"] <= limit for row in rows)
    costs = all(row["G2"]["answers"] < row["G1"]["answers"] for row in rows)
    return YES if fails and holds and costs else HALF if fails or holds else NO


def own_verdict(found: list[dict]) -> str:
    [row] = [row for row in found if row["alpha"] == 0.15]
    checked = row["median_checked"]
    return YES if row["share_certified"] >= 0.5 and checked is not None and checked <= 50 else NO


def usable_certificates(rows: list[dict]) -> list[dict]:
    """Le soglie principali; se mancano entrambe, la più severa che esiste."""
    ready = [row for row in rows if row["threshold"] is not None]
    return [row for row in ready if row["alpha"] in MAIN_ALPHAS] or ready[:1]


def away_verdict(found: dict) -> str:
    rows = {place: usable_certificates(found[place]["certificates"]) for place in PLACES}
    if not all(rows.values()):
        return OPEN
    breaks = all(any((r["risk"] or 0) > r["alpha"] for r in kept) for kept in rows.values())
    notices = all(r["coverage"] < r["arena_coverage"] / 2 for kept in rows.values() for r in kept)
    return YES if breaks and notices else HALF if breaks or notices else NO


def setups_table(found: dict) -> dict:
    setups = found["setups"]
    return {
        "caption": "Risposte giuste secondo il giudice severo, con intervallo al 95%",
        "columns": ["Cosa riceve il modello", "Una risposta sola", "Dopo il voto"],
        "rows": [
            [SETUPS.get(name, name), spread(row["greedy_strict"]), spread(row["vote_strict"])]
            for name, row in sorted(
                setups.items(), key=lambda item: -item[1]["vote_strict"]["mean"]
            )
        ],
    }


def signals_table(found: dict) -> dict:
    rows = [(label, found["signals"][name]) for name, label in SIGNALS.items()]
    return {
        "caption": "Quanto ogni indizio distingue le risposte giuste: 0,5 è il caso, 1 è perfetto",
        "columns": ["Indizio", "AUROC", "Intervallo al 95%"],
        "rows": [
            [label, number(row["auroc"], 3), f"{number(row['low'], 3)}–{number(row['high'], 3)}"]
            for label, row in sorted(rows, key=lambda row: -row[1]["auroc"])
        ],
    }


def guarantees_table(found: dict, alpha: float) -> dict:
    return {
        "caption": f"Errore massimo {100 * alpha:.0f}%, garanzia calcolata su "
        f"{found['databases']} database",
        "columns": ["Garanzia", "Promessa mancata", "Risposte date", "Non risponde mai"],
        "rows": [
            [label, *(percent(found["by_alpha"][str(alpha)][name][key]) for key in
                      ("broken", "answers", "silent"))]
            for name, label in GUARANTEES.items()
        ],
    }  # fmt: skip


def own_table(found: list[dict]) -> dict:
    return {
        "caption": "Risposte da controllare a mano sul proprio database",
        "columns": [
            "Errore massimo",
            "Ottengono la garanzia",
            "Con il ricontrollo",
            "Risposte da controllare (mediana)",
            "Domande da fare per trovarle (mediana)",
        ],
        "rows": [
            [
                f"{100 * row['alpha']:.0f}%",
                percent(row["share_certified"]),
                percent(row["recheck"]["share_certified"]),
                *(
                    "–" if row[key] is None else number(row[key], 0)
                    for key in ("median_checked", "median_questions")
                ),
            ]
            for row in found
        ],
    }


def away_tables(found: dict, arena: dict) -> list[dict]:
    rows = []
    for place, label in PLACES.items():
        # Il verdetto usa solo le soglie principali; qui si vedono tutte.
        for row in found[place]["certificates"]:
            if row["threshold"] is not None:
                rows.append(
                    [
                        f"{label.split(',')[0]}, massimo {100 * row['alpha']:.0f}%",
                        percent(row["risk"]),
                        f"{row['errors']} su {row['answers']}",
                        percent(row["coverage"]),
                        percent(row["arena_coverage"]),
                    ]
                )
    accuracy = {"Spider, prova principale": arena["accuracy"]["strict"]} | {
        label: found[place]["accuracy"] for place, label in PLACES.items()
    }
    return [
        {
            "caption": "Le soglie della prova principale, usate altrove",
            "columns": [
                "Dove", "Errore vero", "Sbagliate", "Risposte date", "Risposte date su Spider",
            ],
            "rows": rows,
        },
        {
            "caption": "Risposte giuste se il sistema rispondesse sempre",
            "columns": ["Dove", "Giudice severo"],
            "rows": [[label, spread(value)] for label, value in accuracy.items()],
        },
    ]  # fmt: skip


def measured(results: Path) -> dict[str, dict]:
    """Verdetto e tabelle di D2-D5; D1 è stata misurata prima delle regole e ha solo la tabella."""

    def read(name: str):
        return json.loads((results / f"{name}.json").read_text("utf-8"))

    guarantees = read("guarantees")["strict"]
    away, own, signals = read("away"), read("own_database"), read("signals")
    return {
        "D1": {"tables": [setups_table(read("configuration"))]},
        "D2": {"outcome": signals_verdict(signals), "tables": [signals_table(signals)]},
        "D3": {
            "outcome": guarantees_verdict(guarantees),
            "tables": [guarantees_table(guarantees, alpha) for alpha in MAIN_ALPHAS],
        },
        "D4": {"outcome": own_verdict(own), "tables": [own_table(own)]},
        "D5": {"outcome": away_verdict(away), "tables": away_tables(away, read("arena"))},
    }


def findings(results: Path, conclusions: Path) -> dict:
    """Unisce verdetti e tabelle, calcolati, al testo scritto a mano dopo averli letti."""
    written, rows = json.loads(conclusions.read_text("utf-8")), []
    for name, found in measured(results).items():
        row = written["findings"][name] | found
        rows.append(row | {"confirmed": row["outcome"] == YES})
    return {"findings": rows, "limits": written["limits"]}
