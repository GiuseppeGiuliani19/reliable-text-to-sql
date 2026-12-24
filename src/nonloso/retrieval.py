"""Il RAG: recupera domande simili già risolte e i valori del database citati nella domanda."""

import re
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .data import Question
from .sandbox import connect
from .schema import quote, read_schema

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
MAX_DISTINCT_VALUES = 5000
STOPWORDS = {
    "the", "and", "for", "are", "with", "what", "which", "who", "how", "many", "all", "that", "of",
    "name", "names", "number", "each", "list", "show", "find", "from", "have", "has", "not", "than",
    "in", "is", "by", "to", "on", "at", "or", "an", "a", "we", "do", "be", "id",
}  # fmt: skip


@dataclass(frozen=True)
class Match:
    table: str
    column: str
    value: str


class Examples:
    """Indice FAISS delle domande di train. Non restituisce mai esempi dello stesso database."""

    def __init__(self, questions: list[Question], embed):
        import faiss

        self.questions = questions
        self.embed = embed
        vectors = embed([q.text for q in questions])
        self.index = faiss.IndexFlatIP(vectors.shape[1])
        self.index.add(vectors)

    def similar(self, questions: list[Question], k: int) -> list[list[tuple[Question, float]]]:
        """I k esempi più simili a ogni domanda, dal più simile, con SQL tutti diversi."""
        # Un database ha al massimo qualche centinaio di domande: 700 vicini bastano a scartarle.
        n = min(700, len(self.questions))
        scores, ids = self.index.search(self.embed([q.text for q in questions]), n)
        found = []
        for question, row_scores, row_ids in zip(questions, scores, ids, strict=True):
            chosen, seen = [], set()
            for score, i in zip(row_scores, row_ids, strict=True):
                example = self.questions[i]
                if example.database == question.database or example.gold in seen:
                    continue
                seen.add(example.gold)
                chosen.append((example, float(score)))
                if len(chosen) == k:
                    break
            found.append(chosen)
        return found


def embedder(device: str = "cpu"):
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(EMBEDDING_MODEL, device=device)

    def embed(texts: list[str]) -> np.ndarray:
        vectors = model.encode(texts, batch_size=128, normalize_embeddings=True)
        return np.asarray(vectors, dtype="float32")

    return embed


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


@lru_cache(maxsize=128)
def _text_values(path: Path) -> list[tuple[str, str, str, tuple[str, ...]]]:
    values = []
    with closing(connect(path)) as connection:
        for table in read_schema(path).tables:
            for column in table.columns:
                rows = connection.execute(
                    f"select distinct {quote(column.name)} from {quote(table.name)} "
                    f"where typeof({quote(column.name)}) = 'text' "
                    f"and length({quote(column.name)}) between 2 and 60 limit {MAX_DISTINCT_VALUES}"
                )
                for (value,) in rows:
                    words = tuple(_words(value))
                    if words and not all(w in STOPWORDS or w.isdigit() for w in words):
                        values.append((table.name, column.name, value, words))
    return values


def values_in_question(path: Path, text: str, limit: int = 5) -> list[Match]:
    """I valori del database scritti nella domanda, per esteso: "Palermo" -> clienti.citta."""
    padded = f" {' '.join(_words(text))} "
    found = [
        (len(words), Match(table, column, value))
        for table, column, value, words in _text_values(path)
        if f" {' '.join(words)} " in padded
    ]
    found.sort(key=lambda item: -item[0])  # prima i valori più lunghi, che sono i più specifici
    return [match for _, match in found[:limit]]
