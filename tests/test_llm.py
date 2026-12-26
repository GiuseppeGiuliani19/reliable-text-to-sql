from reliable_sql.llm import TYPICAL_NEW_TOKENS, plan


def test_plan_covers_everything_once_and_respects_the_limit():
    lengths, rows, limit = [900, 100, 400, 120, 5000], [3, 3, 3, 3, 3], 3000
    groups = plan(lengths, rows, limit)
    assert sorted(i for group in groups for i in group) == [0, 1, 2, 3, 4]
    for group in groups:
        new = sum(rows[i] for i in group) * TYPICAL_NEW_TOKENS
        # Una richiesta enorme resta comunque da sola, non si scarta.
        read = len(group) * max(lengths[i] for i in group)
        assert (read <= limit / 2 and read + new <= limit) or group == [4]
    assert groups == [[1, 3, 2], [0], [4]]
    assert plan([], [], limit) == []
