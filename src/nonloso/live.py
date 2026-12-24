"""Il sistema completo su un database qualunque: dalla domanda alla risposta, o al silenzio."""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .analysis import SECOND_LOOK
from .confidence import NEVER, Confidence
from .data import Question, train_questions
from .instances import instances
from .pipeline import Setup, messages
from .prompts import extract_sql, judgement, outcome
from .retrieval import Examples, embedder, values_in_question
from .schema import describe, read_schema
from .trace import effects, table
from .vote import Attempt, signals, vote

MAX_QUESTION_CHARACTERS = 500


@dataclass(frozen=True)
class Settings:
    """Ciò che gli esperimenti hanno deciso, salvato in `results/system.json`."""

    setup: Setup
    confidence: Confidence
    thresholds: np.ndarray
    starts: dict[str, int]

    @classmethod
    def load(cls, folder: Path) -> "Settings":
        saved = json.loads((folder / "system.json").read_text("utf-8"))
        return cls(
            Setup(**saved["setup"]),
            Confidence.load(folder / "confidence.json"),
            np.array(saved["thresholds"]),
            saved["starts"],
        )


class Answerer:
    def __init__(self, settings: Settings, altered: Path):
        from .llm import LLM

        self.settings, self.altered = settings, altered
        self.index = Examples(train_questions(), embedder())
        self.llm = LLM()

    def __call__(self, path: Path, text: str) -> dict:
        from .llm import Request

        text = " ".join(text.split())[:MAX_QUESTION_CHARACTERS]
        setup, schema = self.settings.setup, read_schema(path)
        question = Question("dal vivo", path.stem, text, "", path)
        [examples] = self.index.similar([question], max(setup.examples, 1))
        [answers] = self.llm.answer([Request(messages(question, examples, setup), setup.samples)])
        tried = [Attempt(extract_sql(a.text), a.logprobs, a.greedy) for a in answers]
        result = vote(tried, path, instances(path, self.altered))
        found = {
            "question": text,
            "schema": describe(schema),
            "values": [[m.table, m.column, m.value] for m in values_in_question(path, text)],
            "examples": [
                {
                    "question": e.text,
                    "sql": e.gold,
                    "database": e.database,
                    "similarity": round(s, 3),
                }
                for e, s in examples[: setup.examples]
            ],
            "attempts": len(tried),
            "groups": [[tried[g.representative].sql, len(g.members)] for g in result.groups],
        }
        if result.chosen is None:
            return found | {"sql": None, "confidence": NEVER, "failed_sql": tried[0].sql}
        sql = result.chosen.sql
        seen = outcome(result.result.columns, result.result.rows)
        [yes] = self.llm.yes([judgement(text, schema, sql, seen)])
        n_columns = sum(len(t.columns) for t in schema.tables)
        clues = signals(result, n_columns, examples[0][1]) | {SECOND_LOOK: float(yes)}
        return found | {
            "sql": sql,
            "confidence": round(self.settings.confidence(clues), 4),
            "effects": effects(self.settings.confidence, clues),
            "result": table(path, sql),
        }
