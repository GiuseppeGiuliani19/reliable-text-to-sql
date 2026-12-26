"""Dai file degli esperimenti a tutto ciò che si pubblica: numeri in `results/`, dati per l'app."""

import json
from pathlib import Path

import numpy as np

from .analysis import (
    ALPHAS,
    Case,
    System,
    away,
    build,
    by_database,
    cases_from,
    certificate,
    error_signals,
    guarantees,
    interval,
    own_database,
)
from .data import train_questions
from .export import export_questions, overview, write_compact
from .pipeline import Setup, read_lines

OWN_ALPHAS = (0.10, 0.15, 0.20, 0.25, 0.30)


def write(path: Path, content) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, ensure_ascii=False, indent=1) + "\n"
    path.write_text(text, "utf-8", newline="\n")


def load_cases(folder: Path, role: str) -> list[Case]:
    looks = read_lines(folder / f"{role}.second_look.jsonl")
    return cases_from(read_lines(folder / f"{role}.evaluated.jsonl"), looks)


def _confidence(system: System, cases: list[Case]) -> np.ndarray:
    return np.array([system.confidence(case.signals) for case in cases])


def _accuracy(cases: list[Case]) -> dict:
    names = [case.database for case in cases]
    return {
        judge: interval(np.array([getattr(case, judge) for case in cases], dtype=float), names)
        for judge in ("simple", "strict")
    }


def analyse(folder: Path, setup: Setup, results: Path) -> dict:
    """D2-D5, una sola volta, con le regole fissate nella specifica."""
    system, arena = build(load_cases(folder, "train")), load_cases(folder, "arena")
    scores = {j: by_database(arena, _confidence(system, arena), j) for j in ("strict", "simple")}
    certificates = [certificate(system, scores["strict"], alpha) for alpha in ALPHAS]
    found = {
        "arena": {
            "questions": len(arena),
            "databases": len(scores["strict"]),
            "accuracy": _accuracy(arena),
        },
        "signals": error_signals(system, arena),
        "guarantees": {judge: guarantees(system, scores[judge], judge) for judge in scores},
        "certificates": certificates,
        "own_database": [own_database(system, scores["strict"], alpha) for alpha in OWN_ALPHAS],
        "away": {
            role: away(system, load_cases(folder, role), certificates)
            for role in ("bird", "termite")
        },
    }
    for name, content in found.items():
        write(results / f"{name}.json", content)
    system.confidence.save(results / "confidence.json")
    write(
        results / "system.json",
        {
            "setup": vars(setup),
            "thresholds": system.thresholds.tolist(),
            "starts": {str(alpha): system.start(alpha) for alpha in ALPHAS},
        },
    )
    return found


def export(folder: Path, questions: list, results: Path, site: Path, findings: dict) -> None:
    """I file statici che l'app legge."""
    system, arena = build(load_cases(folder, "train")), load_cases(folder, "arena")
    library = {question.id: question for question in train_questions()}
    evaluated = read_lines(folder / "arena.evaluated.jsonl")
    answers = folder / "arena.jsonl"
    export_questions(system, questions, arena, site, answers, evaluated, library)
    found = json.loads((results / "guarantees.json").read_text("utf-8"))["strict"]
    write_compact(site / "overview.json", overview(system, arena, {"guarantees": found} | findings))
