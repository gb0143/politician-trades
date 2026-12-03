from politrader.prices import parse_chart


def _payload(dates_prices):
    base = 1704067200
    timestamps = [base + i * 86400 for i, _ in enumerate(dates_prices)]
    return {
        "chart": {
            "result": [
                {
                    "meta": {"gmtoffset": 0},
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [
                            {
                                "open": [p[0] for _, p in dates_prices],
                                "high": [p[1] for _, p in dates_prices],
                                "low": [p[2] for _, p in dates_prices],
                                "close": [p[3] for _, p in dates_prices],
                                "volume": [p[5] for _, p in dates_prices],
                            }
                        ],
                        "adjclose": [{"adjclose": [p[4] for _, p in dates_prices]}],
                    },
                }
            ]
        }
    }


def test_parse_chart():
    rows = parse_chart(_payload([
        ("2024-01-01", (10, 11, 9, 10.5, 10.2, 100)),
        ("2024-01-02", (10.5, 12, 10, 11, 10.8, 200)),
    ]), "XYZ")
    assert len(rows) == 2
    assert rows[0][1] == "2024-01-01"
    assert rows[0][6] == 10.2
    assert rows[1][6] == 10.8
