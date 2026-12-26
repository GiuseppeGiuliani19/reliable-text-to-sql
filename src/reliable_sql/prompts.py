"""Costruisce i messaggi per l'LLM ed estrae l'SQL dalla risposta."""

import re

from .retrieval import Match
from .schema import Schema, _literal, _name, describe

SYSTEM = (
    "You translate questions into SQLite queries. Use only the tables and columns of the schema. "
    "Select exactly what the question asks for, in the same order, and nothing else. "
    "Answer with one SELECT statement and no explanation."
)
JUDGE = (
    "You check SQLite queries. Decide whether the query answers exactly the question: right tables, "
    'right conditions, right columns, nothing missing or added. Answer only "yes" or "no".'
)


def generation(
    question: str,
    schema: Schema,
    examples: list[tuple[str, str]] = (),
    matches: list[Match] = (),
    show_values: bool = True,
) -> list[dict]:
    parts = []
    if examples:
        # Il più simile per ultimo, vicino alla domanda. Sono di altri database: il testo lo dice.
        solved = "\n\n".join(f"Question: {text}\nSQL: {sql}" for text, sql in reversed(examples))
        parts.append(f"Solved questions about OTHER databases, only to show the style:\n\n{solved}")
    parts.append(f"Schema of the database:\n\n{describe(schema, show_values)}")
    if matches:
        found = "\n".join(
            f"{_name(m.table)}.{_name(m.column)} contains {_literal(m.value)}" for m in matches
        )
        parts.append(f"Values of the question found in the database:\n{found}")
    parts.append(f"Question: {question}\nSQL:")
    return [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def judgement(question: str, schema: Schema, sql: str, outcome: str) -> list[dict]:
    user = (
        f"Schema of the database:\n\n{describe(schema)}\n\nQuestion: {question}\n\n"
        f"Query: {sql}\n\nResult: {outcome}\n\nDoes the query answer the question?"
    )
    return [{"role": "system", "content": JUDGE}, {"role": "user", "content": user}]


def outcome(columns: tuple[str, ...], rows: tuple[tuple, ...], limit: int = 5) -> str:
    """Il risultato in poche righe, per il modello che lo deve giudicare."""
    lines = [" | ".join(columns)[:300]]
    lines += [" | ".join(str(value)[:40] for value in row)[:300] for row in rows[:limit]]
    return "\n".join(lines) + f"\n({len(rows)} rows)"


def extract_sql(answer: str) -> str:
    """Il primo SELECT della risposta, senza recinti Markdown e senza punto e virgola finale."""
    fenced = re.search(r"```(?:\w+)?\s*(.*?)(?:```|$)", answer, re.DOTALL)
    text = fenced.group(1) if fenced else answer
    text = " ".join(re.sub(r"--[^\n]*", " ", text).split())
    start = re.search(r"\b(?:select|with)\b", text, re.IGNORECASE)
    text = text[start.start() :] if start else text
    # Il primo punto e virgola fuori dagli apici chiude la query.
    quoted = None
    for i, character in enumerate(text):
        if quoted:
            quoted = None if character == quoted else quoted
        elif character in "'\"`":
            quoted = character
        elif character == ";":
            text = text[:i]
            break
    return text.strip()
