"""Crea `app/example.sqlite`: una libreria inventata, per provare l'app senza un database proprio."""

import random
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "example.sqlite"
TABLES = """
create table authors (id integer primary key, name text not null, country text not null,
    birth_year integer);
create table books (id integer primary key, title text not null,
    author_id integer not null references authors(id), genre text not null,
    price real not null, pages integer not null, stock integer not null);
create table customers (id integer primary key, name text not null, city text not null,
    joined_on date not null);
create table orders (id integer primary key,
    customer_id integer not null references customers(id), ordered_on date not null,
    status text not null);
create table order_items (order_id integer not null references orders(id),
    book_id integer not null references books(id), quantity integer not null,
    primary key (order_id, book_id));
"""
FIRST = [
    "Ada",
    "Bruno",
    "Carla",
    "Dario",
    "Elena",
    "Fabio",
    "Gaia",
    "Hugo",
    "Irene",
    "Luca",
    "Marta",
    "Nora",
    "Omar",
    "Pia",
    "Rosa",
]
LAST = [
    "Alberti",
    "Bassi",
    "Conti",
    "Deledda",
    "Esposito",
    "Ferri",
    "Galli",
    "Longo",
    "Marino",
    "Neri",
    "Orsini",
    "Pace",
]
PLACES = [
    "Harbour",
    "Garden",
    "Winter",
    "Glass",
    "Silent",
    "Copper",
    "Northern",
    "Paper",
    "Hidden",
    "Last",
]
THINGS = [
    "Letters",
    "Lighthouse",
    "Map",
    "Orchard",
    "Clock",
    "Bridge",
    "Archive",
    "Island",
    "Recipe",
    "Voyage",
]


def main() -> None:
    rng = random.Random(7)
    OUT.unlink(missing_ok=True)

    def day() -> str:
        return (date(2024, 1, 1) + timedelta(days=rng.randrange(700))).isoformat()

    def names(n: int) -> list[str]:
        return [f"{a} {b}" for a, b in rng.sample([(a, b) for a in FIRST for b in LAST], n)]

    titles = rng.sample([f"The {a} {b}" for a in PLACES for b in THINGS], 60)
    countries = ["Italy", "France", "Spain", "Ireland", "Japan", "Brazil"]
    genres = ["novel", "poetry", "history", "science", "cooking"]
    cities = ["Naples", "Rome", "Milan", "Turin", "Palermo", "Bologna"]
    states = ["delivered"] * 7 + ["shipped", "cancelled", "returned"]
    with closing(sqlite3.connect(OUT)) as db, db:
        db.executescript(TABLES)
        db.executemany(
            "insert into authors values (?, ?, ?, ?)",
            [
                (i, n, rng.choice(countries), rng.randint(1930, 1995))
                for i, n in enumerate(names(20), 1)
            ],
        )
        db.executemany(
            "insert into books values (?, ?, ?, ?, ?, ?, ?)",
            [
                (i, title, rng.randint(1, 20), rng.choice(genres), rng.randint(16, 70) / 2,
                 rng.randint(90, 720), rng.randint(0, 40))
                for i, title in enumerate(titles, 1)
            ],
        )  # fmt: skip
        db.executemany(
            "insert into customers values (?, ?, ?, ?)",
            [(i, name, rng.choice(cities), day()) for i, name in enumerate(names(80), 1)],
        )
        for order in range(1, 301):
            db.execute(
                "insert into orders values (?, ?, ?, ?)",
                (order, rng.randint(1, 70), day(), rng.choice(states)),
            )
            for book in rng.sample(range(1, 61), rng.randint(1, 4)):
                db.execute(
                    "insert into order_items values (?, ?, ?)", (order, book, rng.randint(1, 3))
                )


if __name__ == "__main__":
    main()
