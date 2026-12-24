"""Dalle domande alle query scelte, con gli indizi di ognuna. Ogni passo riprende da dove era.

1. `generate`: l'LLM scrive più tentativi per domanda (GPU).
2. `evaluate`: i tentativi si eseguono, votano e si confrontano con il riferimento (CPU).
3. `second_look`: l'LLM rilegge la query scelta e dice se risponde alla domanda (GPU).
"""

import json
import os
import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass
from itertools import batched
from pathlib import Path

from .data import Question
from .instances import instances
from .judge import judge, seeds_from
from .prompts import extract_sql, generation, judgement, outcome
from .retrieval import Examples, values_in_question
from .sandbox import run
from .schema import read_schema
from .vote import Attempt, signals, vote

ALTERED = Path("artifacts/altered")  # per il voto: si possono fare su qualunque database
JUDGING = Path("artifacts/judging")  # per il giudice: contengono i valori dei riferimenti
CHUNK = 48
N_JUDGING = 20  # chi giudica guarda più versioni di chi vota


@dataclass(frozen=True)
class Setup:
    """Cosa si dà all'LLM insieme alla domanda."""

    name: str
    examples: int = 0  # domande simili già risolte
    values: bool = False  # esempi di valori nello schema e valori citati nella domanda
    random_examples: bool = False  # esempi a caso invece che simili, per confronto
    samples: int = 8


def read_lines(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    records = {}
    for line in path.read_text("utf-8").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:  # riga lasciata a metà da un'interruzione: si rifà
            continue
        records[record["id"]] = record
    return records


def _append(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as file:
        file.writelines(json.dumps(record, ensure_ascii=False) + "\n" for record in records)


def _pick_examples(questions: list[Question], setup: Setup, index: Examples):
    if setup.random_examples:
        chosen = []
        for question in questions:
            pool = [e for e in index.questions if e.database != question.database]
            chosen.append(
                [(e, 0.0) for e in random.Random(question.id).sample(pool, setup.examples)]
            )
        return chosen
    return index.similar(questions, max(setup.examples, 1))


def messages(question: Question, examples: list, setup: Setup) -> list[dict]:
    return generation(
        question.text,
        read_schema(question.path),
        [(example.text, example.gold) for example, _ in examples[: setup.examples]],
        values_in_question(question.path, question.text) if setup.values else (),
        show_values=setup.values,
    )


def generate(questions: list[Question], setup: Setup, index: Examples, llm, out: Path) -> None:
    from .llm import Request

    done = read_lines(out)
    todo = [question for question in questions if question.id not in done]
    for start in range(0, len(todo), CHUNK):
        chunk = todo[start : start + CHUNK]
        found = _pick_examples(chunk, setup, index)
        requests = [
            Request(messages(q, examples, setup), setup.samples)
            for q, examples in zip(chunk, found, strict=True)
        ]
        _append(
            out,
            [
                {
                    "id": question.id,
                    "similarity": examples[0][1] if examples else 0.0,
                    "examples": [example.id for example, _ in examples[: setup.examples]],
                    "answers": [
                        [a.text, [round(p, 5) for p in a.logprobs], a.greedy] for a in answers
                    ],
                }
                for question, examples, answers in zip(
                    chunk, found, llm.answer(requests), strict=True
                )
            ],
        )
        print(f"{out.stem}: {len(done) + start + len(chunk)}/{len(questions)}", flush=True)


def attempts(record: dict) -> list[Attempt]:
    return [Attempt(extract_sql(text), tuple(lp), greedy) for text, lp, greedy in record["answers"]]


def _prepare(path: Path, golds: list[str]) -> None:
    instances(path, ALTERED)
    instances(path, JUDGING, N_JUDGING, seeds_from(golds, path))


def prepare_databases(questions: list[Question], pool) -> None:
    """Crea le versioni alterate, una volta per database: poi i processi le leggono soltanto."""
    golds: dict[Path, list[str]] = {}
    for question in questions:
        golds.setdefault(question.path, []).append(question.gold)
    list(pool.map(_prepare, golds.keys(), golds.values()))


def _evaluate(question: Question, record: dict) -> dict:
    altered = instances(question.path, ALTERED)
    judging = instances(question.path, JUDGING, N_JUDGING)
    tried = attempts(record)
    result = vote(tried, question.path, altered)
    [greedy] = [attempt.sql for attempt in tried if attempt.greedy]
    chosen = result.chosen
    n_columns = sum(len(table.columns) for table in read_schema(question.path).tables)
    verdicts = {
        sql: asdict(judge(sql, question.gold, question.path, judging))
        for sql in {greedy, *([chosen.sql] if chosen else [])}
    }
    return {
        "id": question.id,
        "database": question.database,
        "greedy": greedy,
        "greedy_verdict": verdicts[greedy],
        "sql": chosen.sql if chosen else None,
        "verdict": verdicts[chosen.sql] if chosen else {"simple": False, "strict": False},
        "groups": [[result.attempts[g.representative].sql, len(g.members)] for g in result.groups],
        "signals": signals(result, n_columns, record["similarity"]) if chosen else None,
    }


def evaluate(questions: list[Question], answers: Path, out: Path) -> dict[str, dict]:
    done, records = read_lines(out), read_lines(answers)
    todo = [q for q in questions if q.id not in done and q.id in records]
    workers = max(1, min(6, (os.cpu_count() or 2) - 2))
    if todo:
        with ProcessPoolExecutor(workers) as pool:
            prepare_databases(questions, pool)
            results = pool.map(_evaluate, todo, [records[q.id] for q in todo], chunksize=4)
            for n, batch in enumerate(batched(results, 100)):
                _append(out, list(batch))
                print(f"{out.stem}: {n * 100 + len(batch)}/{len(todo)}", flush=True)
    return read_lines(out)


def second_look(questions: list[Question], evaluated: dict[str, dict], llm, out: Path) -> None:
    done = read_lines(out)
    todo = [q for q in questions if q.id not in done and evaluated[q.id]["sql"]]
    for start in range(0, len(todo), CHUNK):
        chunk = todo[start : start + CHUNK]
        prompts = []
        for question in chunk:
            sql = evaluated[question.id]["sql"]
            result = run(question.path, sql)
            shown = outcome(result.columns, result.rows)
            prompts.append(judgement(question.text, read_schema(question.path), sql, shown))
        scores = llm.yes(prompts)
        _append(out, [{"id": q.id, "yes": float(s)} for q, s in zip(chunk, scores, strict=True)])
        print(f"{out.stem}: {len(done) + start + len(chunk)}", flush=True)
