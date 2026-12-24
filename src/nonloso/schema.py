"""Legge lo schema di un database SQLite e lo racconta al modello in poche righe."""

from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .sandbox import connect

MAX_VALUE_CHARACTERS = 40
MAX_COLUMNS_WITH_EXAMPLES = 100


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    primary_key: bool
    examples: tuple = ()


@dataclass(frozen=True)
class ForeignKey:
    column: str
    table: str
    target: str


@dataclass(frozen=True)
class Table:
    name: str
    columns: tuple[Column, ...]
    foreign_keys: tuple[ForeignKey, ...]
    rows: int


@dataclass(frozen=True)
class Schema:
    tables: tuple[Table, ...]

    @property
    def n_columns(self) -> int:
        return sum(len(table.columns) for table in self.tables)


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def table_names(connection) -> list[str]:
    rows = connection.execute(
        "select name from sqlite_master where type = 'table' and name not like 'sqlite\\_%' "
        "escape '\\' order by rowid"
    )
    return [name for (name,) in rows]


def _examples(connection, table: str, column: str, n: int) -> tuple:
    """I valori più frequenti: per una colonna di categorie sono quelli che contano."""
    rows = connection.execute(
        f"select {quote(column)} from (select {quote(column)} from {quote(table)} limit 20000) "
        f"where {quote(column)} is not null and {quote(column)} <> '' "
        f"group by 1 order by count(*) desc, 1 limit {n}"
    )
    return tuple(value for (value,) in rows)


@lru_cache(maxsize=512)
def read_schema(path: Path, n_examples: int = 3) -> Schema:
    with closing(connect(path)) as connection:
        names = table_names(connection)
        primary = {}
        tables = []
        for name in names:
            info = connection.execute(f"pragma table_info({quote(name)})").fetchall()
            primary[name.lower()] = next((row[1] for row in info if row[5]), None)
            tables.append((name, info))
        result = []
        for name, info in tables:
            columns = tuple(
                Column(
                    row[1], row[2], bool(row[5]), _examples(connection, name, row[1], n_examples)
                )
                for row in info
            )
            keys = tuple(
                # Se la chiave esterna non dice a quale colonna punta, è la chiave primaria.
                ForeignKey(row[3], row[2], row[4] or primary.get(row[2].lower()) or row[3])
                for row in connection.execute(f"pragma foreign_key_list({quote(name)})")
            )
            rows = connection.execute(f"select count(*) from {quote(name)}").fetchone()[0]
            result.append(Table(name, columns, keys, rows))
    return Schema(tuple(result))


def _literal(value) -> str:
    if isinstance(value, bytes):
        return "x''"
    if not isinstance(value, str):
        return f"{value:g}" if isinstance(value, float) else str(value)
    text = " ".join(value.split())
    text = text if len(text) <= MAX_VALUE_CHARACTERS else text[:MAX_VALUE_CHARACTERS] + "…"
    return "'" + text.replace("'", "''") + "'"


def _name(name: str) -> str:
    return name if name.isidentifier() else quote(name)


def describe(schema: Schema, examples: bool = True) -> str:
    """Una riga per tabella: nome(colonna tipo [chiave] = esempi, ...), poi i collegamenti.

    Negli schemi enormi gli esempi si tolgono: occuperebbero tutto lo spazio del modello.
    """
    examples = examples and sum(len(t.columns) for t in schema.tables) <= MAX_COLUMNS_WITH_EXAMPLES
    lines = []
    for table in schema.tables:
        parts = []
        for column in table.columns:
            part = f"{_name(column.name)} {column.type.split('(')[0].lower() or 'text'}"
            part += " pk" if column.primary_key else ""
            if examples and column.examples and not column.primary_key:
                part += " = " + "|".join(_literal(value) for value in column.examples)
            parts.append(part)
        lines.append(f"{_name(table.name)}({', '.join(parts)})")
    links = [
        f"{_name(table.name)}.{_name(key.column)} -> {_name(key.table)}.{_name(key.target)}"
        for table in schema.tables
        for key in table.foreign_keys
    ]
    return "\n".join(lines + (["Links: " + ", ".join(links)] if links else []))
