import sqlite3

import pytest

SHOP = """
create table clienti (id integer primary key, nome text, citta text);
create table ordini (
    id integer primary key, cliente_id integer references clienti(id), totale real, data text
);
insert into clienti values (1,'Anna','Palermo'), (2,'Bruno','Roma'), (3,'Carla','Palermo');
insert into ordini values (1,1,50.0,'2026-01-02'), (2,1,20.0,'2026-02-03'), (3,2,50.0,'2026-02-04');
"""


@pytest.fixture
def shop(tmp_path):
    path = tmp_path / "negozio.sqlite"
    connection = sqlite3.connect(path)
    connection.executescript(SHOP)
    connection.commit()
    connection.close()
    return path
