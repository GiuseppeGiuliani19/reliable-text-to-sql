"""Le due prove fuori casa: BIRD, con database veri e domande difficili, e Termite, in italiano.

I due archivi si scaricano una volta (istruzioni nel README) e restano in `data/`, fuori da Git.
Termite è cifrato perché i suoi autori non vogliono che finisca nei dati di addestramento degli LLM:
qui non se ne pubblica nemmeno una riga in chiaro.
"""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import sqlglot
from sqlglot import expressions as exp

from .data import DATA, Question
from .sandbox import QueryRefused, run

BIRD = DATA / "bird"
TERMITE = DATA / "termite"
TOO_SLOW = {40}  # la query di riferimento non finisce entro 15 secondi


def bird_questions() -> list[Question]:
    lines = (BIRD / "data/mini_dev_sqlite.jsonl").read_text("utf-8").splitlines()
    questions = []
    for row in map(json.loads, lines):
        if row["question_id"] in TOO_SLOW:
            continue
        # BIRD accompagna molte domande con una spiegazione dei termini: senza, non hanno risposta.
        hint = f" (Hint: {row['evidence'].strip()})" if row.get("evidence", "").strip() else ""
        [path] = (BIRD / "databases").rglob(f"{row['db_id']}/{row['db_id']}.sqlite")
        questions.append(
            Question(
                id=f"bird-{row['question_id']}",
                database=row["db_id"],
                text=" ".join(row["question"].split()) + hint,
                gold=" ".join(row["SQL"].split()),
                path=path,
            )
        )
    return questions


def _to_sqlite(query: str) -> str:
    """Traduce una query MySQL, comprese le funzioni sulle date che SQLite chiama diversamente."""
    parts = {exp.Year: "%Y", exp.Month: "%m", exp.Day: "%d"}

    def dates(node: exp.Expression) -> exp.Expression:
        if type(node) not in parts:
            return node
        value = node.this.this if isinstance(node.this, exp.TsOrDsToDate) else node.this
        return sqlglot.parse_one(
            f"cast(strftime('{parts[type(node)]}', {value.sql('sqlite')}) as integer)", "sqlite"
        )

    return sqlglot.parse_one(query, read="mysql").transform(dates).sql("sqlite")


def _works(question: Question) -> bool:
    try:
        run(question.path, question.gold)
    except QueryRefused:
        return False
    return True


def termite_questions() -> list[Question]:
    """Le domande il cui riferimento funziona: alcuni citano colonne che nel database non ci sono."""
    source = TERMITE / "extracted/Termite/databases"
    rows = json.loads((source / "queries.json").read_text("utf-8"))
    questions = []
    for i, row in enumerate(rows):
        name = row["db_id"]
        path = TERMITE / "sqlite" / f"{name}.sqlite"
        if not path.exists():
            build_sqlite((source / name / f"{name}.sql").read_text("utf-8"), path)
        gold = _to_sqlite(row["query"])
        questions.append(Question(f"termite-{i}", name, row["original"].strip(), gold, path))
    return [question for question in questions if _works(question)]


def _foreign_keys(statement: exp.Expression) -> list[exp.Expression]:
    return [key.copy() for key in statement.find_all(exp.ForeignKey)]


def _simplify(table: exp.Create, extra_keys: list[exp.Expression]) -> str:
    """Una tabella MySQL ridotta a ciò che SQLite capisce: colonne, chiavi e collegamenti."""
    parts, primary = [], []
    for item in table.this.expressions:
        if isinstance(item, exp.ColumnDef):
            kind = item.args["kind"].this.name if item.args.get("kind") else "TEXT"
            text = kind in {"ENUM", "SET", "VARCHAR", "CHAR", "TEXT"}
            number = "INT" in kind or kind == "BOOLEAN"
            sqlite_type = "text" if text else "integer" if number else kind.lower()
            parts.append(f'"{item.name}" {sqlite_type}')
            if item.find(exp.PrimaryKeyColumnConstraint):
                primary.append(item.name)
        elif isinstance(item, exp.PrimaryKey):
            primary += [column.name for column in item.expressions]
    if primary:
        parts.append(f"primary key ({', '.join(f'"{name}"' for name in primary)})")
    for key in [*_foreign_keys(table), *extra_keys]:
        reference = key.args["reference"].this
        columns = ", ".join(f'"{column.name}"' for column in key.expressions)
        target = reference.this.name if isinstance(reference, exp.Schema) else reference.name
        names = reference.expressions if isinstance(reference, exp.Schema) else []
        targets = f" ({', '.join(f'"{n.name}"' for n in names)})" if names else ""
        parts.append(f'foreign key ({columns}) references "{target}"{targets}')
    return f'create table "{table.this.this.name}" ({", ".join(parts)})'


def build_sqlite(script: str, path: Path) -> None:
    """Traduce un archivio MySQL. Esegue solo le creazioni di tabelle e gli inserimenti."""
    statements = [s for s in sqlglot.parse(script, read="mysql") if s is not None]
    added: dict[str, list[exp.Expression]] = {}
    for statement in statements:
        if isinstance(statement, exp.Alter):
            added.setdefault(statement.this.name.lower(), []).extend(_foreign_keys(statement))
    partial = path.with_suffix(".parziale")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial.unlink(missing_ok=True)
    with closing(sqlite3.connect(partial)) as connection:
        for statement in statements:
            if isinstance(statement, exp.Create) and statement.args.get("kind") == "TABLE":
                name = statement.this.this.name.lower()
                connection.execute(_simplify(statement, added.get(name, [])))
            elif isinstance(statement, exp.Insert):
                connection.execute(statement.sql("sqlite"))
        connection.commit()
    partial.replace(path)
