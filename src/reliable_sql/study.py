"""Gli esperimenti della tesi, un comando per fase. Ogni fase riprende da dove era rimasta.

python -m reliable_sql.study judge       il giudice severo riconosce gli errori tipici?
python -m reliable_sql.study tuning      tentativi con ogni configurazione, sui database dedicati
python -m reliable_sql.study choose      scelta della configurazione
python -m reliable_sql.study generate    tentativi su train, arena e prove fuori casa
python -m reliable_sql.study evaluate    esecuzione, voto e giudizio
python -m reliable_sql.study second-look l'LLM rilegge le query scelte
python -m reliable_sql.study report      risultati in results/ e dati per l'app
"""

import argparse
import json
from pathlib import Path

from .analysis import configurations
from .data import arena_questions, sample, split_databases, train_questions
from .findings import findings
from .pipeline import Setup, evaluate, generate, second_look
from .report import analyse, export, write
from .shift import bird_questions, termite_questions
from .strength import measure

ARTIFACTS = Path("artifacts")
RESULTS = Path("results")
CONCLUSIONS = Path("docs/conclusioni.json")  # scritte a mano, dopo aver letto i risultati
SITE_DATA = Path("app/data")
SETUPS = {
    setup.name: setup
    for setup in (
        Setup("schema"),
        Setup("schema+valori", values=True),
        Setup("schema+esempi", examples=4),
        Setup("tutto", examples=4, values=True),
        Setup("tutto, esempi a caso", examples=4, values=True, random_examples=True),
    )
}
PER_TUNING_DATABASE = 6
PER_TRAIN_DATABASE = 12
WITHOUT_DATA = {"music_2"}  # tutte le tabelle vuote: ogni query sembrerebbe giusta


def tuning_set():
    questions = train_questions()
    tuning, _ = split_databases(questions)
    return sample(questions, tuning, PER_TUNING_DATABASE)


def roles():
    """Le domande per stimare la confidenza, l'arena dove si giudica e le due prove fuori casa."""
    questions = train_questions()
    _, estimation = split_databases(questions)
    estimation = [name for name in estimation if name not in WITHOUT_DATA]
    return {
        "train": sample(questions, estimation, PER_TRAIN_DATABASE),
        "arena": arena_questions(),
        "bird": bird_questions(),
        "termite": termite_questions(),
    }


def slug(name: str) -> str:
    return name.replace(", ", "-").replace(" ", "-").replace("+", "-")


def chosen_setup() -> Setup:
    return SETUPS[json.loads((RESULTS / "configuration.json").read_text("utf-8"))["chosen"]]


def _index():
    from .retrieval import Examples, embedder

    return Examples(train_questions(), embedder())


def run_tuning() -> None:
    from .llm import LLM

    questions, index, llm = tuning_set(), _index(), LLM()
    for setup in SETUPS.values():
        generate(questions, setup, index, llm, ARTIFACTS / f"tuning/{slug(setup.name)}.jsonl")


def run_choose() -> None:
    evaluated = {}
    for setup in SETUPS.values():
        answers = ARTIFACTS / f"tuning/{slug(setup.name)}.jsonl"
        evaluated[setup.name] = evaluate(
            tuning_set(), answers, answers.with_suffix(".evaluated.jsonl")
        )
    found = configurations(
        evaluated, {name for name, setup in SETUPS.items() if setup.random_examples}
    )
    write(RESULTS / "configuration.json", found)
    print("Configurazione scelta:", found["chosen"])


def run_judge() -> None:
    summary, _ = measure(roles()["train"])
    write(RESULTS / "judge.json", summary)


def run_generate() -> None:
    from .llm import LLM

    index, llm = _index(), LLM()
    for role, questions in roles().items():
        generate(questions, chosen_setup(), index, llm, ARTIFACTS / f"{role}.jsonl")


def run_evaluate() -> None:
    for role, questions in roles().items():
        evaluate(questions, ARTIFACTS / f"{role}.jsonl", ARTIFACTS / f"{role}.evaluated.jsonl")


def run_second_look() -> None:
    from .llm import LLM
    from .pipeline import read_lines

    llm = LLM()
    for role, questions in roles().items():
        evaluated = read_lines(ARTIFACTS / f"{role}.evaluated.jsonl")
        ready = [question for question in questions if question.id in evaluated]
        second_look(ready, evaluated, llm, ARTIFACTS / f"{role}.second_look.jsonl")


def run_report() -> None:
    analyse(ARTIFACTS, chosen_setup(), RESULTS)
    found = findings(RESULTS, CONCLUSIONS)
    export(ARTIFACTS, arena_questions(), RESULTS, SITE_DATA, found)


STEPS = {
    "judge": run_judge,
    "tuning": run_tuning,
    "choose": run_choose,
    "generate": run_generate,
    "evaluate": run_evaluate,
    "second-look": run_second_look,
    "report": run_report,
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("step", choices=STEPS)
    STEPS[parser.parse_args().step]()


if __name__ == "__main__":
    main()
