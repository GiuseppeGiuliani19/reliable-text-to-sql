from reliable_sql.schema import describe, read_schema


def test_describes_tables_keys_and_frequent_values(shop):
    text = describe(read_schema(shop))
    assert (
        "clienti(id integer pk, nome text = 'Anna'|'Bruno'|'Carla', citta text = 'Palermo'" in text
    )
    assert "ordini.cliente_id -> clienti.id" in text


def test_values_can_be_left_out(shop):
    assert "Palermo" not in describe(read_schema(shop), examples=False)
