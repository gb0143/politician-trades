from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path

from .config import Settings
from .models import FilingInfo, Politician, TradeInfo


def connect(settings: Settings | None = None, path: Path | None = None) -> sqlite3.Connection:
    db_path = path or (settings.db_path if settings else Path("data/politrader.db"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    schema = (Path(__file__).resolve().parent.parent / "schema.sql").read_text()
    conn.executescript(schema)
    conn.commit()


def _new_id() -> str:
    return uuid.uuid4().hex


def upsert_politician(conn: sqlite3.Connection, person: Politician) -> str:
    row = conn.execute(
        "SELECT id FROM politicians WHERE branch=? AND source_key=?",
        (person.branch, person.source_key),
    ).fetchone()
    if row:
        conn.execute(
            "UPDATE politicians SET full_name=?, first_name=?, last_name=?, party=?, "
            "state=?, district=?, agency=?, updated_at=datetime('now') WHERE id=?",
            (
                person.full_name,
                person.first_name,
                person.last_name,
                person.party,
                person.state,
                person.district,
                person.agency,
                row["id"],
            ),
        )
        return row["id"]
    pid = _new_id()
    conn.execute(
        "INSERT INTO politicians(id,branch,full_name,first_name,last_name,party,state,"
        "district,agency,source_key) VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            pid,
            person.branch,
            person.full_name,
            person.first_name,
            person.last_name,
            person.party,
            person.state,
            person.district,
            person.agency,
            person.source_key,
        ),
    )
    return pid


def upsert_filing(
    conn: sqlite3.Connection, politician_id: str, filing: FilingInfo
) -> tuple[str, bool]:
    row = conn.execute(
        "SELECT id FROM filings WHERE source=? AND source_doc_id=?",
        (filing.source, filing.source_doc_id),
    ).fetchone()
    if row:
        return row["id"], False
    fid = _new_id()
    conn.execute(
        "INSERT INTO filings(id,politician_id,source,source_doc_id,filing_type,"
        "filing_date,disclosure_date,filing_url,raw_path,source_hash) "
        "VALUES(?,?,?,?,?,?,?,?,?,?)",
        (
            fid,
            politician_id,
            filing.source,
            filing.source_doc_id,
            filing.filing_type,
            filing.filing_date,
            filing.disclosure_date,
            filing.filing_url,
            filing.raw_path,
            filing.source_hash,
        ),
    )
    return fid, True


def insert_trades(
    conn: sqlite3.Connection,
    filing_id: str,
    politician_id: str,
    trades: list[TradeInfo],
) -> tuple[int, int]:
    """Insert trades for a filing. Returns (seen, inserted)."""
    seen = len(trades)
    inserted = 0
    for trade in trades:
        row = conn.execute(
            "SELECT id FROM trades WHERE filing_id=? AND source_trade_index=?",
            (filing_id, trade.source_trade_index),
        ).fetchone()
        if row:
            continue
        amount_mid = (trade.amount_low + trade.amount_high) / 2 if (
            trade.amount_low is not None and trade.amount_high is not None
        ) else None
        conn.execute(
            "INSERT INTO trades(id,filing_id,politician_id,source_trade_index,"
            "trade_date,notification_date,direction,asset_name,ticker,asset_type,owner,"
            "amount_text,amount_low,amount_high,amount_mid,raw_text,resolve_confidence)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                _new_id(),
                filing_id,
                politician_id,
                trade.source_trade_index,
                trade.trade_date,
                trade.notification_date,
                trade.direction,
                trade.asset_name,
                trade.ticker,
                trade.asset_type,
                trade.owner,
                trade.amount_text,
                trade.amount_low,
                trade.amount_high,
                amount_mid,
                trade.raw_text,
                trade.resolve_confidence,
            ),
        )
        inserted += 1
    return seen, inserted


def upsert_document_request(
    conn: sqlite3.Connection,
    *,
    request_key: str,
    politician_id: str | None,
    official_name: str,
    agency: str | None,
    title: str | None,
    document_type: str,
    doc_date: str | None,
    request_form_url: str | None,
) -> bool:
    row = conn.execute(
        "SELECT id FROM document_requests WHERE request_key=?", (request_key,)
    ).fetchone()
    if row:
        return False
    conn.execute(
        "INSERT INTO document_requests(id,request_key,politician_id,official_name,"
        "agency,title,document_type,doc_date,request_form_url)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (
            _new_id(),
            request_key,
            politician_id,
            official_name,
            agency,
            title,
            document_type,
            doc_date,
            request_form_url,
        ),
    )
    return True


def start_ingest_run(conn: sqlite3.Connection, source: str, parameters: dict | None) -> str:
    rid = _new_id()
    conn.execute(
        "INSERT INTO ingest_runs(id,source,parameters) VALUES(?,?,?)",
        (rid, source, json.dumps(parameters or {})),
    )
    return rid


def finish_ingest_run(
    conn: sqlite3.Connection,
    run_id: str,
    *,
    filings_seen: int,
    filings_new: int,
    trades_seen: int,
    trades_new: int,
    errors: int,
    notes: str | None = None,
) -> None:
    conn.execute(
        "UPDATE ingest_runs SET ended_at=datetime('now'), filings_seen=?,"
        " filings_new=?, trades_seen=?, trades_new=?, errors=?, notes=? WHERE id=?",
        (filings_seen, filings_new, trades_seen, trades_new, errors, notes, run_id),
    )
    conn.commit()


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    out: dict[str, int] = {}
    for table in (
        "politicians",
        "filings",
        "trades",
        "prices",
        "document_requests",
        "ingest_runs",
        "simulation_runs",
        "trade_simulations",
        "politician_simulations",
    ):
        out[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return out


def upsert_prices(conn: sqlite3.Connection, rows: list[tuple]) -> int:
    """Insert price rows (upserting on conflict). Returns new rows added."""
    inserted = 0
    for row in rows:
        exists = conn.execute(
            "SELECT 1 FROM prices WHERE ticker=? AND date=?", (row[0], row[1])
        ).fetchone()
        if exists:
            conn.execute(
                "UPDATE prices SET open=?, high=?, low=?, close=?, adj_close=?, volume=?"
                " WHERE ticker=? AND date=?",
                (*row[2:8], row[0], row[1]),
            )
            continue
        conn.execute(
            "INSERT INTO prices(ticker, date, open, high, low, close, adj_close, volume, source)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            row,
        )
        inserted += 1
    return inserted


def create_simulation_run(
    conn: sqlite3.Connection,
    *,
    run_label: str,
    entry_rule: str = "next_trading_day_close",
    horizons: list[int] | None = None,
    weighting: str = "equal",
) -> str:
    run_id = _new_id()
    horizons = horizons or [30, 90, 180]
    conn.execute(
        "INSERT INTO simulation_runs(id, run_label, entry_rule, horizons, weighting)"
        " VALUES(?, ?, ?, ?, ?)",
        (run_id, run_label, entry_rule, ",".join(str(h) for h in horizons), weighting),
    )
    return run_id


def add_trade_simulation(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    trade_id: str | None,
    signal_key: str,
    politician_id: str,
    ticker: str,
    entry_date: str,
    exit_date: str,
    horizon: int,
    entry_price: float,
    exit_price: float,
    trade_return: float,
    benchmark_return: float,
    excess_return: float,
) -> None:
    conn.execute(
        "INSERT INTO trade_simulations(id, simulation_run_id, trade_id, signal_key,"
        " politician_id, ticker, entry_date, exit_date, horizon_days, entry_price,"
        " exit_price, trade_return, benchmark_return, excess_return)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            _new_id(),
            run_id,
            trade_id,
            signal_key,
            politician_id,
            ticker,
            entry_date,
            exit_date,
            horizon,
            entry_price,
            exit_price,
            trade_return,
            benchmark_return,
            excess_return,
        ),
    )


def add_politician_simulation(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    politician_id: str,
    horizon: int,
    trades_count: int,
    mean_return: float | None,
    benchmark_mean: float | None,
    excess_mean: float | None,
    win_rate: float | None,
) -> None:
    conn.execute(
        "INSERT INTO politician_simulations(id, simulation_run_id, politician_id,"
        " horizon_days, trades_count, mean_return, benchmark_mean_return,"
        " excess_mean_return, win_rate) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            _new_id(),
            run_id,
            politician_id,
            horizon,
            trades_count,
            mean_return,
            benchmark_mean,
            excess_mean,
            win_rate,
        ),
    )
