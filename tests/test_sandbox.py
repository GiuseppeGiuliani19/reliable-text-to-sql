import time

import pytest

from reliable_sql.sandbox import QueryRefused, run


def test_reads_rows_and_column_names(shop):
    result = run(shop, "select nome, citta from clienti order by id limit 1;")
    assert result.columns == ("nome", "citta")
    assert result.rows == (("Anna", "Palermo"),)


@pytest.mark.parametrize(
    "sql",
    [
        "drop table clienti",
        "delete from clienti",
        "update clienti set nome = 'x'",
        "insert into clienti values (9, 'x', 'y')",
        "create table nuova (a)",
        "create temp table nuova (a)",
        "with x as (select 1) insert into clienti select 9, 'x', 'y'",
        "pragma writable_schema = 1",
        "pragma table_info(clienti)",
        "vacuum into 'copia.sqlite'",
        "attach database 'altro.sqlite' as altro",
        "select 1; drop table clienti",
        "select load_extension('x')",
        "select writefile('x', 'y')",
        "begin",
        "",
        "-- solo un commento",
        "select * from tabella_inventata",
        "non è sql",
        "select '\0'",
    ],
)
def test_everything_but_a_single_read_is_refused(shop, sql):
    before = shop.read_bytes()
    with pytest.raises(QueryRefused):
        run(shop, sql)
    assert shop.read_bytes() == before
    assert [p.name for p in shop.parent.iterdir()] == [shop.name]


@pytest.mark.parametrize(
    "sql",
    [
        "with recursive n(i) as (select 1 union all select i + 1 from n) select count(*) from n",
        (
            "select count(*) from ordini a, ordini b, ordini c, ordini d, ordini e, ordini f, ordini g,"
            " ordini h, ordini i, ordini l, ordini m, ordini n, ordini o, ordini p, ordini q, ordini r"
        ),
    ],
)
def test_endless_queries_are_stopped(shop, sql):
    start = time.perf_counter()
    with pytest.raises(QueryRefused, match="secondi"):
        run(shop, sql, max_seconds=0.3)
    assert time.perf_counter() - start < 2


def test_huge_results_and_values_are_refused(shop):
    many = "with recursive n(i) as (select 1 union all select i + 1 from n) select i from n"
    with pytest.raises(QueryRefused, match="righe"):
        run(shop, many, max_rows=100)
    with pytest.raises(QueryRefused):
        run(shop, "select replace(hex(zeroblob(5000000)), '00', 'aaaaaaaa')")
    # printf non dà errore: restituisce NULL invece di superare il limite.
    assert run(shop, "select printf('%2000000d', 1)").rows == ((None,),)


def test_many_large_values_do_not_fill_the_memory(shop):
    # Ogni valore è sotto il limite, ma tutti insieme sarebbero 2,7 GB.
    rows = "with recursive n(i) as (select 1 union all select i + 1 from n where i < 3000)"
    with pytest.raises(QueryRefused, match="troppo grande"):
        run(shop, f"{rows} select printf('%900000d', i) from n")
