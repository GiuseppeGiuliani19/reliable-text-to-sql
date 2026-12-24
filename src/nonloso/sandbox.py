"""Esegue l'SQL scritto da un LLM senza fidarsene: sola lettura, con tempo, righe e memoria limitati.

Le difese sono a strati e non dipendono dal testo della query, che si può sempre camuffare:
SQLite apre il file in sola lettura, un autorizzatore ammette solo le operazioni di lettura, e un
contatore interrompe chi dura troppo.
"""

import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

MAX_SECONDS = 5.0
MAX_ROWS = 10_000
MAX_VALUE_BYTES = 1_000_000
MAX_RESULT_BYTES = 20_000_000
MAX_SQL_CHARACTERS = 10_000
ALLOWED = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}
# Funzioni che toccano file o codice, o che servono solo a consumare memoria.
FORBIDDEN_FUNCTIONS = {
    "load_extension", "readfile", "writefile", "edit", "fts3_tokenizer", "randomblob", "zeroblob",
}  # fmt: skip


class QueryRefused(Exception):
    """La query non è stata eseguita fino in fondo; il messaggio si può mostrare."""


@dataclass(frozen=True)
class Result:
    columns: tuple[str, ...]
    rows: tuple[tuple, ...]
    seconds: float


def _authorize(action, first, second, _database, _trigger) -> int:
    if action not in ALLOWED:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in FORBIDDEN_FUNCTIONS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def _text(value: bytes) -> str:
    return value.decode("utf-8", "replace")  # alcuni database di Spider hanno testi mal codificati


def connect(path: Path) -> sqlite3.Connection:
    """Connessione in sola lettura. `immutable` evita anche i file di blocco accanto al database."""
    connection = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    connection.text_factory = _text
    return connection


def _fetch(cursor: sqlite3.Cursor, max_rows: int) -> list[tuple]:
    rows, size = [], 0
    for row in cursor:
        size += sum(len(value) for value in row if isinstance(value, str | bytes))
        if len(rows) == max_rows:
            raise QueryRefused(f"Il risultato supera {max_rows} righe.")
        if size > MAX_RESULT_BYTES:
            raise QueryRefused("Il risultato è troppo grande.")
        rows.append(row)
    return rows


def run(path: Path, sql: str, max_seconds: float = MAX_SECONDS, max_rows: int = MAX_ROWS) -> Result:
    if len(sql) > MAX_SQL_CHARACTERS:
        raise QueryRefused("La query è troppo lunga.")
    with closing(connect(path)) as connection:
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES)
        connection.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        connection.set_authorizer(_authorize)
        start = time.perf_counter()
        connection.set_progress_handler(lambda: time.perf_counter() - start > max_seconds, 10_000)
        try:
            cursor = connection.execute(sql)
            if cursor.description is None:
                raise QueryRefused("La query non legge dati.")
            rows = _fetch(cursor, max_rows)
        except (sqlite3.Error, sqlite3.Warning, ValueError, OverflowError) as error:
            if "interrupted" in str(error):
                raise QueryRefused(f"La query dura più di {max_seconds:g} secondi.") from error
            raise QueryRefused(str(error)) from error
        columns = tuple(column[0] for column in cursor.description)
        return Result(columns, tuple(rows), time.perf_counter() - start)
