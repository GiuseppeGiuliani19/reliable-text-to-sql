"""Le domande di Spider e i ruoli dei database. Nessun database ha due ruoli."""

import hashlib
import random
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

DATA = Path("data")
SPIDER = "EuricoGVP/spider_sql_complete"
SPIDER_COMMIT = "b5a1b94bd35163ea8eea94fe298f9597fca1626b"
EXCLUDED = {"formula_1"}  # la stessa del BIRD usato per la prova di spostamento
N_TUNING_DATABASES = 40


@dataclass(frozen=True)
class Question:
    id: str
    database: str
    text: str
    gold: str
    path: Path


def download_spider(folder: Path = DATA / "spider") -> Path:
    from huggingface_hub import snapshot_download

    if not (folder / "questions").exists():
        snapshot_download(
            SPIDER, repo_type="dataset", revision=SPIDER_COMMIT, local_dir=folder, max_workers=4
        )
    return folder


def _spider(split: str, source: str | None = None) -> list[Question]:
    import pyarrow.parquet as pq

    folder = download_spider()
    [file] = (folder / "questions").glob(f"{split}-*.parquet")
    columns = ["question_id", "source", "db_id", "question", "sql"]
    return [
        Question(
            id=f"{split}-{row['question_id']}",
            database=row["db_id"],
            text=" ".join(row["question"].split()),
            gold=" ".join(row["sql"].split()),
            path=folder / "databases" / row["db_id"] / f"{row['db_id']}.sqlite",
        )
        for row in pq.read_table(file, columns=columns).to_pylist()
        if source is None or row["source"] == source
    ]


def train_questions() -> list[Question]:
    return [q for q in _spider("train", "spider") if q.database not in EXCLUDED]


def arena_questions() -> list[Question]:
    return _spider("validation") + _spider("test")


def _rank(name: str) -> str:
    """Ordine a caso ma fisso, che non dipende da quali altri database ci sono."""
    return hashlib.sha256(name.encode()).hexdigest()


def split_databases(questions: list[Question]) -> tuple[list[str], list[str]]:
    """Database di train per scegliere la configurazione e per stimare la confidenza."""
    names = sorted({q.database for q in questions}, key=_rank)
    return names[:N_TUNING_DATABASES], names[N_TUNING_DATABASES:]


def sample(
    questions: list[Question], databases: list[str], per_database: int, seed: int = 0
) -> list[Question]:
    """Al massimo per_database domande da ogni database, senza ripetere la stessa query."""
    groups = defaultdict(list)
    for question in questions:
        groups[question.database].append(question)
    chosen = []
    for name in databases:
        rng = random.Random(f"{seed}-{name}")
        pool, seen = rng.sample(groups[name], len(groups[name])), set()
        for question in pool:
            # Spider ha due formulazioni per quasi ogni query: ne basta una.
            if question.gold.lower() not in seen and len(seen) < per_database:
                seen.add(question.gold.lower())
                chosen.append(question)
    return chosen
