import pytest

from reliable_sql.instances import instances
from reliable_sql.judge import judge, seeds_from
from reliable_sql.vote import Attempt, signals, vote

PALERMO = "select count(*) from clienti where citta = 'Palermo'"
PALERMO_AGAIN = "SELECT COUNT(id) FROM clienti WHERE citta = 'Palermo'"
BY_CHANCE = "select count(*) from ordini where totale = 50.0"  # anche qui 2, ma non c'entra
BROKEN = "select telefono from clienti"


@pytest.fixture
def altered(shop, tmp_path):
    return instances(shop, tmp_path / "alterati")


def attempt(sql, logprob=-0.1, greedy=False):
    return Attempt(sql, (logprob, logprob), greedy)


def test_vote_groups_by_result_and_not_by_text(shop, altered):
    result = vote([attempt(BY_CHANCE), attempt(PALERMO), attempt(PALERMO_AGAIN)], shop, altered)
    assert result.chosen.sql in (PALERMO, PALERMO_AGAIN)
    assert [len(group.members) for group in result.groups] == [2, 1]
    assert result.result.rows == ((2,),)


def test_altered_data_separate_what_agrees_by_chance(shop, altered):
    attempts = [attempt(BY_CHANCE), attempt(PALERMO), attempt(PALERMO_AGAIN)]
    assert len(vote(attempts, shop, altered=[]).groups) == 1
    result = vote(attempts, shop, altered)
    assert result.agreement == 1 and len(result.groups[0].members) == 2


def test_ties_go_to_the_more_confident_attempt(shop, altered):
    result = vote([attempt(BY_CHANCE, -2.0), attempt(PALERMO, -0.1)], shop, altered)
    assert result.chosen.sql == PALERMO


def test_broken_queries_never_win(shop, altered):
    result = vote([attempt(BROKEN), attempt(BROKEN), attempt(PALERMO)], shop, altered)
    assert result.chosen.sql == PALERMO
    assert signals(result, 7, 0.5)["failed"] == pytest.approx(2 / 3)
    nothing = vote([attempt(BROKEN)], shop, altered)
    assert nothing.chosen is None and nothing.result is None


def test_signals_describe_agreement_and_structure(shop, altered):
    sql = (
        "select citta, count(*) from clienti where id in (select cliente_id from ordini) group by 1"
    )
    found = signals(vote([attempt(sql, greedy=True), attempt(sql)], shop, altered), 7, 0.8)
    assert found["agreement_altered"] == found["margin"] == found["greedy_agrees"] == 1
    assert found["entropy"] == pytest.approx(0)
    assert (found["tables"], found["nested"], found["grouped"]) == (2, 1, 1)
    assert found["similarity"] == 0.8


def test_strict_judge_catches_the_right_number_for_the_wrong_reason(shop, altered):
    assert judge(PALERMO_AGAIN, PALERMO, shop, altered).strict
    lucky = judge(BY_CHANCE, PALERMO, shop, altered)
    assert lucky.simple and not lucky.strict
    for wrong in (BROKEN, None, "select count(*) from clienti"):
        assert judge(wrong, PALERMO, shop, altered).simple is False


def test_seeds_let_the_judge_see_the_boundary(shop, tmp_path):
    gold = "select count(*) from ordini where totale > 33"
    seeds = seeds_from([gold], shop)
    assert seeds == {("ordini", "totale"): [32, 33, 34]}
    blind = instances(shop, tmp_path / "ciechi", 20)
    seeded = instances(shop, tmp_path / "seminati", 20, seeds)
    nearly = gold.replace(">", ">=")
    assert judge(nearly, gold, shop, blind).strict
    assert not judge(nearly, gold, shop, seeded).strict


def test_seeds_read_aliases_text_and_quotes(shop):
    golds = [
        "select 1 from clienti as c join ordini as o on c.id = o.cliente_id where c.citta = 'Bari'",
        'select 1 from clienti where nome like "%nn%" and citta != "Lecce"',
        "questo non è sql",
    ]
    assert seeds_from(golds, shop) == {
        ("clienti", "citta"): ["Bari", "Lecce"],
        ("clienti", "nome"): ["nn"],
    }


def test_a_broken_reference_is_an_error_and_not_a_verdict(shop, altered):
    with pytest.raises(ValueError, match="riferimento"):
        judge(PALERMO, BROKEN, shop, altered)
