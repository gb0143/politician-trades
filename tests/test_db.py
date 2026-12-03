from pathlib import Path

from politrader import db
from politrader.config import Settings
from politrader.models import FilingInfo, Politician, TradeInfo


def _settings(tmp_path):
    settings = Settings()
    settings.db_path = tmp_path / "test.db"
    settings.raw_dir = tmp_path / "raw"
    return settings


def test_upserts_are_idempotent(tmp_path):
    settings = _settings(tmp_path)
    conn = db.connect(settings)
    db.init_db(conn)
    person = Politician(branch="house", full_name="Hon. Robert B. Aderholt", first_name="Robert B.", last_name="Aderholt", source_key="house:aderholt-robert-b.-al04", state="AL", district="04")
    pid = db.upsert_politician(conn, person)
    assert pid == db.upsert_politician(conn, person)
    filing = FilingInfo(source="house_clerk", source_doc_id="20032062", filing_type="periodic", filing_date="2025-09-10", disclosure_date="2025-09-10")
    fid, first = db.upsert_filing(conn, pid, filing)
    _, second = db.upsert_filing(conn, pid, filing)
    assert first and not second
    trade = TradeInfo(source_trade_index=0, asset_name="GSK plc (GSK)", direction="SELL", trade_date="2025-07-28")
    seen, inserted = db.insert_trades(conn, fid, pid, [trade])
    assert (seen, inserted) == (1, 1)
    assert db.insert_trades(conn, fid, pid, [trade])[1] == 0
    counts = db.counts(conn)
    assert counts["politicians"] == 1
    assert counts["filings"] == 1
    assert counts["trades"] == 1
    conn.close()
    assert (tmp_path / "test.db").exists()
