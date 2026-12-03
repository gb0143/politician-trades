from politrader import db
from politrader.app.data import signals
from politrader.config import Settings
from politrader.models import FilingInfo, Politician, TradeInfo


def _seed(tmp_path):
    settings = Settings()
    settings.db_path = tmp_path / "status.db"
    settings.raw_dir = tmp_path / "raw"
    conn = db.connect(settings)
    db.init_db(conn)
    pid = db.upsert_politician(conn, Politician(branch="house", full_name="Recent Trader", first_name="Recent", last_name="Trader", source_key="house:trader-recent"))
    filing = FilingInfo(source="house_clerk", source_doc_id="f1", filing_type="periodic", filing_date="2025-11-20", disclosure_date="2025-11-20")
    fid, _ = db.upsert_filing(conn, pid, filing)
    db.insert_trades(conn, fid, pid, [TradeInfo(source_trade_index=0, asset_name="Acme (ACME)", direction="BUY", trade_date="2025-11-18", ticker="ACME")])
    import datetime

    dates = []
    cur = datetime.date(2025, 11, 1)
    while cur <= datetime.date(2025, 11, 30):
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur += datetime.timedelta(days=1)
    db.upsert_prices(conn, [("ACME", d, 0, 0, 0, 100, 100, 100, "yahoo") for d in dates])
    conn.commit()
    return settings, conn


def test_recent_signal_is_active_not_closed(tmp_path):
    settings, conn = _seed(tmp_path)
    rows = signals(conn, today="2025-11-28")
    assert len(rows) == 1
    assert rows[0]["status"] == "active"
    assert rows[0]["entry_date"] == "2025-11-21"
