"""Prepara i dati che l'app mostra: file JSON statici, così i risultati si vedono senza server."""

import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from .analysis import DELTA, Case, System, by_database, certificate, curve
from .confidence import NEVER
from .data import Question
from .pipeline import attempts, read_lines
from .retrieval import values_in_question
from .schema import describe, read_schema
from .trace import effects, table

PERCENTS = range(5, 31)


def write_compact(path: Path, content) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    path.write_text(text, "utf-8", newline="\n")


def _tables(question: Question, sql: str | None) -> tuple[dict | None, dict]:
    return (table(question.path, sql) if sql else None), table(question.path, question.gold)


def export_questions(
    system: System,
    questions: list[Question],
    cases: list[Case],
    folder: Path,
    answers: Path,
    evaluated: dict[str, dict],
    library: dict[str, Question],
) -> None:
    """Un file per database: lo schema e il percorso completo di ogni domanda."""
    records, by_id = read_lines(answers), {case.id: case for case in cases}
    with ProcessPoolExecutor(4) as pool:
        sqls = [evaluated[question.id]["sql"] for question in questions]
        tables = list(pool.map(_tables, questions, sqls, chunksize=16))
    groups = defaultdict(list)
    for question, (result, gold_result) in zip(questions, tables, strict=True):
        record, found, case = records[question.id], evaluated[question.id], by_id[question.id]
        similar = [library[i] for i in record["examples"]]
        item = {
            "id": question.id,
            "question": question.text,
            "values": [
                [m.table, m.column, m.value]
                for m in values_in_question(question.path, question.text)
            ],
            "examples": [
                {"question": e.text, "sql": e.gold, "database": e.database} for e in similar
            ],
            "attempts": len(record["answers"]),
            "groups": found["groups"],
            "sql": found["sql"],
            "confidence": round(system.confidence(case.signals), 4),
            "gold": question.gold,
            "gold_result": gold_result,
            "simple": case.simple,
            "strict": case.strict,
        }
        if case.signals is None:
            item["failed_sql"] = attempts(record)[0].sql
        else:
            item |= {"result": result, "effects": effects(system.confidence, case.signals)}
        groups[question.database].append(item)
    for name, items in groups.items():
        path = next(q.path for q in questions if q.database == name)
        write_compact(
            folder / "db" / f"{name}.json",
            {"name": name, "schema": describe(read_schema(path)), "questions": items},
        )


def overview(system: System, cases: list[Case], results: dict) -> dict:
    confidence = [round(system.confidence(case.signals), 4) for case in cases]
    zones = defaultdict(list)
    for case, value in zip(cases, confidence, strict=True):
        zones[case.database].append([case.id, value, int(case.strict), int(case.simple)])
    scores = by_database(cases, np.array(confidence), "strict")
    return {
        "delta": DELTA,
        "never": NEVER,
        "databases": [
            {"name": name, "questions": rows}
            for name, rows in sorted(zones.items(), key=lambda item: (-len(item[1]), item[0]))
        ],
        "certificates": {str(p): certificate(system, scores, p / 100) for p in PERCENTS},
        "curve": curve(scores, system.thresholds),
        **results,
    }
