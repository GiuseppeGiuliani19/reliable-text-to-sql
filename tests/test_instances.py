import sqlite3
from contextlib import closing

from reliable_sql.compare import same_result
from reliable_sql.instances import instances
from reliable_sql.sandbox import run


def differ(paths, first, second):
    return any(not same_result(run(p, first).rows, run(p, second).rows, False) for p in paths)


def test_lucky_queries_are_exposed(shop, tmp_path):
    # Nel database originale Bruno ha un solo ordine ed è l'unico di Roma: le due query coincidono.
    right = "select nome from clienti where citta = 'Roma'"
    lucky = "select nome from clienti where id = 2"
    assert run(shop, right).rows == run(shop, lucky).rows
    assert differ(instances(shop, tmp_path / "versioni"), right, lucky)


def test_equivalent_queries_stay_equivalent(shop, tmp_path):
    paths = instances(shop, tmp_path / "versioni")
    pairs = [
        # Vero solo se ogni ordine trova il suo cliente.
        ("select count(*) from ordini", "select count(*) from ordini o join clienti c on c.id = o.cliente_id"),
        ("select max(totale) from ordini", "select totale from ordini order by totale desc limit 1"),
        ("select count(id) from clienti", "select count(distinct id) from clienti"),
        ("select nome from clienti", "select distinct nome from clienti"),
    ]  # fmt: skip
    for first, second in pairs:
        assert not differ(paths, first, second), first


def test_instances_are_repeatable_and_leave_the_source_alone(shop, tmp_path):
    before = shop.read_bytes()
    query = "select * from ordini"
    first = [run(p, query).rows for p in instances(shop, tmp_path / "a", 3)]
    second = [run(p, query).rows for p in instances(shop, tmp_path / "b", 3)]
    assert first == second
    assert len(set(first)) > 1
    assert shop.read_bytes() == before


def test_reserved_names_and_odd_text_survive(tmp_path):
    source = tmp_path / "strano.sqlite"
    connection = sqlite3.connect(source)
    connection.execute('create table "order" ("group" text, "a b" int)')
    connection.executemany('insert into "order" values (?, ?)', [("è 'x'", 1), (None, 2), ("y", 2)])
    connection.commit()
    connection.close()
    [path] = instances(source, tmp_path / "versioni", 1)
    assert run(path, 'select count(*) from "order"').rows[0][0] >= 1


def test_seeding_keeps_unique_names_unique(shop, tmp_path):
    seeds = {("clienti", "nome"): ["Dario", "Elena"], ("clienti", "citta"): ["Bari"]}
    names, cities = set(), set()
    for path in instances(shop, tmp_path / "seminati", 20, seeds):
        found = [name for (name,) in run(path, "select nome from clienti").rows]
        assert len(set(found)) == len(found)
        names |= set(found)
        cities |= {city for (city,) in run(path, "select citta from clienti").rows}
    assert {"Dario", "Elena"} <= names and "Bari" in cities


def test_generated_columns_and_table_checks_do_not_stop_the_copies(tmp_path):
    source = tmp_path / "negozio.sqlite"
    with closing(sqlite3.connect(source)) as connection:
        connection.execute(
            "create table righe (id integer primary key, prezzo real, scontato real, "
            "totale real generated always as (prezzo * 2) virtual, check (scontato <= prezzo))"
        )
        rows = [(i, i * 10.0, i * 10.0 - 1) for i in range(1, 30)]
        connection.executemany("insert into righe values (?, ?, ?)", rows)
        connection.commit()
    for copy in instances(source, tmp_path / "copie", 3):
        assert run(copy, "select count(*) from righe where totale = prezzo * 2").rows[0][0] > 0
