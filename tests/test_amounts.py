from politrader.amounts import parse_bounds


def test_amount_range():
    assert parse_bounds("$1,001 - $15,000") == (1001, 15000)


def test_amount_dot_separator():
    assert parse_bounds("$50.001 - $100.000") == (50001, 100000)


def test_amount_none():
    assert parse_bounds(None) == (None, None)
    assert parse_bounds("") == (None, None)
