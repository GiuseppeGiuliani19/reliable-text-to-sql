"""Versioni alterate di un database, per scoprire le query giuste solo per caso.

Il database mediano di Spider ha 39 righe: "stipendio massimo" e "ultimo assunto" possono indicare
la stessa persona per pura coincidenza. Su dieci versioni diverse dei dati la coincidenza sparisce.

Ogni versione resta un database plausibile, altrimenti separerebbe anche query equivalenti:
- chiavi primarie e colonne uniche restano uniche, e ogni chiave esterna trova la sua riga;
- i valori vengono sempre dalla stessa colonna, così i filtri della domanda trovano ancora qualcosa;
- un testo senza doppioni nell'originale (un nome, un codice) resta senza doppioni.

Chi giudica conosce le query di riferimento e può chiedere di seminare i loro valori: con una soglia
di 100, servono righe con 99, 100 e 101 per distinguere "maggiore" da "maggiore o uguale".
"""

import random
import sqlite3
from contextlib import closing
from pathlib import Path

from .sandbox import connect
from .schema import quote, table_names

N_INSTANCES = 10
MAX_ROWS_PER_TABLE = 3000
SEEDED = 0.3  # quota di celle che riceve un valore seminato
RELINKED = 0.3  # quota di collegamenti spostati su un'altra riga

Seeds = dict[tuple[str, str], list]  # (tabella, colonna) in minuscolo -> valori


def _read(connection, name: str) -> dict:
    info = connection.execute(f"pragma table_info({quote(name)})").fetchall()
    columns = [row[1] for row in info]
    unique = {row[1] for row in info if row[5]}
    for _, index, is_unique, *_ in connection.execute(f"pragma index_list({quote(name)})"):
        if is_unique:
            unique |= {r[2] for r in connection.execute(f"pragma index_info({quote(index)})")}
    keys = [
        (row[3], row[2].lower(), row[4])
        for row in connection.execute(f"pragma foreign_key_list({quote(name)})")
        if row[3] in columns
    ]
    # Per nome e non con `*`: le colonne calcolate non sono in `info` e si ricreano da sole.
    listed = ", ".join(quote(column) for column in columns)
    rows = connection.execute(
        f"select {listed} from {quote(name)} limit {MAX_ROWS_PER_TABLE}"
    ).fetchall()
    primary = [row[1] for row in info if row[5]]
    return {"columns": columns, "unique": unique, "keys": keys, "rows": rows, "primary": primary}


def _shuffled_columns(table: dict, protected: set[str], rng: random.Random) -> list[list]:
    """Nuovi valori per le colonne libere, pescati sempre dalla colonna stessa."""
    columns = [list(column) for column in zip(*table["rows"], strict=True)]
    for i, name in enumerate(table["columns"]):
        if name in protected or rng.random() < 0.25:
            continue
        values = columns[i]
        texts = [value for value in values if isinstance(value, str)]
        if texts and len(set(texts)) == len(texts):
            rng.shuffle(values)
        else:
            columns[i] = [rng.choice(values) if rng.random() < 0.6 else value for value in values]
    return columns


def _sow(column: list, wanted: list, rng: random.Random) -> list:
    if any(isinstance(v, str) for v in column) and len(set(column)) == len(column):
        # Un nome che era unico resta unico: ogni valore si semina una volta sola, se manca.
        missing = [value for value in wanted if value not in column and rng.random() < 0.7]
        for value, i in zip(missing, rng.sample(range(len(column)), len(column)), strict=False):
            column[i] = value
        return column
    return [rng.choice(wanted) if rng.random() < SEEDED else value for value in column]


def _parent(tables: dict[str, dict], target_name: str, target_column: str | None):
    """La tabella a cui punta una chiave esterna e la posizione della colonna, se esistono."""
    target = tables.get(target_name)
    if target is None:
        return None
    wanted = target_column or (target["primary"] or target["columns"])[0]
    names = [name.lower() for name in target["columns"]]
    return (target, names.index(wanted.lower())) if wanted.lower() in names else None


def _relink(tables: dict[str, dict], seeds: Seeds, rng: random.Random) -> None:
    """Sposta parte dei collegamenti su altre righe esistenti, così cambiano anche i conteggi."""
    present = {
        (name, table["columns"][i]): [row[i] for row in table["rows"]]
        for name, table in tables.items()
        for i in range(len(table["columns"]))
    }
    for name, table in tables.items():
        for column, target_name, target_column in table["keys"]:
            found = _parent(tables, target_name, target_column)
            if found is None or column in table["unique"] or not table["rows"]:
                continue
            target, j = found
            choices = [v for v in present[target_name, target["columns"][j]] if v is not None]
            if not choices:
                continue
            wanted = [v for v in seeds.get((name, column.lower()), ()) if v in set(choices)]
            i = table["columns"].index(column)
            for r, row in enumerate(table["rows"]):
                value, draw = row[i], rng.random()
                if wanted and draw < SEEDED:
                    value = rng.choice(wanted)
                elif draw < SEEDED + RELINKED and value is not None:
                    value = rng.choice(choices)
                table["rows"][r] = (*row[:i], value, *row[i + 1 :])


def _drop_orphans(tables: dict[str, dict]) -> None:
    """Toglie le righe che puntano a righe sparite, finché ogni collegamento torna."""
    changed = True
    while changed:
        changed = False
        for table in tables.values():
            for column, target_name, target_column in table["keys"]:
                found = _parent(tables, target_name, target_column)
                if found is None:
                    continue
                target, j = found
                present = {row[j] for row in target["rows"]}
                i = table["columns"].index(column)
                kept = [row for row in table["rows"] if row[i] is None or row[i] in present]
                # Se l'originale è già incoerente non si svuota la tabella: si lascia com'è.
                if kept and len(kept) < len(table["rows"]):
                    table["rows"], changed = kept, True


def alter(source: Path, target: Path, seed: int, seeds: Seeds | None = None) -> None:
    rng, seeds = random.Random(seed), seeds or {}
    with closing(connect(source)) as connection:
        names = table_names(connection)
        ddl = connection.execute(
            "select sql from sqlite_master where type = 'table' and name not like 'sqlite\\_%' "
            "escape '\\' order by rowid"
        ).fetchall()
        tables = {name.lower(): _read(connection, name) for name in names}

    pointed = {
        (target_name, (column or "").lower())
        for table in tables.values()
        for _, target_name, column in table["keys"]
    }
    for name, table in tables.items():
        if not table["rows"]:
            continue
        protected = set(table["unique"]) | {column for column, *_ in table["keys"]}
        protected |= {c for c in table["columns"] if (name, c.lower()) in pointed}
        columns = _shuffled_columns(table, protected, rng)
        for i, column in enumerate(table["columns"]):
            wanted = seeds.get((name, column.lower()))
            if wanted and column not in protected:
                columns[i] = _sow(columns[i], wanted, rng)
        rows = list(zip(*columns, strict=True))
        keep = rng.uniform(0.5, 1.0)
        kept = [row for row in rows if rng.random() < keep]
        table["rows"] = kept or [rng.choice(rows)]
    _relink(tables, seeds, rng)
    _drop_orphans(tables)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.unlink(missing_ok=True)
    with closing(sqlite3.connect(target)) as connection:
        connection.text_factory = bytes
        # Mescolando i valori una regola tra due colonne può saltare: qui non importa.
        connection.execute("pragma ignore_check_constraints = on")
        for (statement,) in ddl:
            connection.execute(statement)
        for name in names:
            table = tables[name.lower()]
            if table["rows"]:
                listed = ", ".join(quote(column) for column in table["columns"])
                marks = ", ".join("?" * len(table["columns"]))
                connection.executemany(
                    f"insert into {quote(name)} ({listed}) values ({marks})", table["rows"]
                )
        connection.commit()


def instances(
    source: Path, folder: Path, n: int = N_INSTANCES, seeds: Seeds | None = None
) -> list[Path]:
    """Le versioni alterate di un database; le crea la prima volta."""
    paths = [folder / source.stem / f"{seed}.sqlite" for seed in range(n)]
    for seed, path in enumerate(paths):
        if not path.exists():
            partial = path.with_suffix(".parziale")
            alter(source, partial, seed, seeds)
            partial.replace(path)
    return paths
