from politrader import db
from politrader.config import Settings
from politrader.models import FilingInfo, Politician, TradeInfo
from politrader.simulate import dedupe_signals, rankings, simulate


def _settings(tmp_path):
    settings = Settings()
    settings.db_path = tmp_path / "sim.db"
    settings.raw_dir = tmp_path / "raw"
    return settings


def _seed(tmp_path):
    settings = _settings(tmp_path)
    conn = db.connect(settings)
    db.init_db(conn)
    pid = db.upsert_politician(conn, Politician(branch="senate", full_name="Alice Adams", first_name="Alice", last_name="Adams", source_key="senate:adams-alice"))
    filing = FilingInfo(source="senate_efd", source_doc_id="f1", filing_type="periodic", filing_date="2024-01-03", disclosure_date="2024-01-03")
    fid, _ = db.upsert_filing(conn, pid, filing)
    # Two duplicate trades, one via a second filing, must dedupe to one signal.
    filing2 = FilingInfo(source="senate_efd", source_doc_id="f2", filing_type="annual", filing_date="2024-02-01", disclosure_date="2024-02-01")
    fid2, _ = db.upsert_filing(conn, pid, filing2)
    db.insert_trades(conn, fid, pid, [TradeInfo(source_trade_index=0, asset_name="Acme (ACME)", direction="BUY", trade_date="2024-01-02", ticker="ACME")])
    db.insert_trades(conn, fid2, pid, [TradeInfo(source_trade_index=0, asset_name="Acme (ACME)", direction="BUY", trade_date="2024-01-02", ticker="ACME")])
    # 40 trading days of prices rising by 1% per day for ACME, flat for SPY.
    dates = [f"2024-01-{str(i).zfill(2)}" for i in range(2, 32)] + [f"2024-02-{str(i).zfill(2)}" for i in range(1, 32)]
    # Dates above are synthetic; use ISO strings in sequence: all months.
    # Instead build rows from 2024-01-01 to 2024-03-15 via a date counter.
    import datetime
    dates = []
    cur = datetime.date(2024, 1, 1)
    while cur <= datetime.date(2024, 3, 15):
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur += datetime.timedelta(days=1)
    for ticker, values in [
        ("ACME", [100 * (1.01 ** i) for i in range(len(dates))]),
        ("SPY", [100.0] * len(dates)),
    ]:
        rows = [(ticker, date, 0, 0, 0, val, val, 100, "yahoo") for date, val in zip(dates, values)]
        db.upsert_prices(conn, rows)
    conn.commit()
    return settings, conn


def test_dedupe_and_simulation(tmp_path):
    settings, conn = _seed(tmp_path)
    signals = dedupe_signals(conn)
    assert len(signals) == 1
    # Disclosure is earliest filing: 2024-01-03, entry is first trading day after.
    assert signals[0]["disclosure_date"] == "2024-01-03"
    result = simulate(settings, horizons=[2, 5])
    assert result["signals_with_prices"] == 1
    assert result["trade_simulations"] == 2
    conn.close()
    conn2 = db.connect(settings)
    ranked = rankings(conn2, horizon=2, min_trades=1)
    assert ranked[0]["full_name"] == "Alice Adams"
    assert ranked[0]["mean_return"] > 0
    assert ranked[0]["benchmark_mean_return"] == 0
    assert ranked[0]["excess_mean_return"] == ranked[0]["mean_return"]
    conn2.close()
