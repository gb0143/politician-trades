"""Read-only queries for the web app."""
from __future__ import annotations

import datetime
import bisect

from .. import db
from ..config import Settings
from ..simulate import dedupe_signals, latest_run_id


def stats(conn) -> dict:
    return db.counts(conn)


def _sim_map(conn, run_id: str | None) -> dict:
    if run_id is None:
        return {}
    out = {}
    for row in conn.execute(
        "SELECT signal_key, horizon_days, entry_date, exit_date, trade_return,"
        " benchmark_return, excess_return FROM trade_simulations"
        " WHERE simulation_run_id=?",
        (run_id,),
    ).fetchall():
        out[(row[0], row[1])] = {
            "entry_date": row[2],
            "exit_date": row[3],
            "trade_return": row[4],
            "benchmark_return": row[5],
            "excess_return": row[6],
        }
    return out


def _price_calendars(conn, tickers):
    calendars = {}
    for ticker in tickers:
        rows = conn.execute(
            "SELECT date, adj_close FROM prices WHERE ticker=? AND adj_close IS NOT NULL ORDER BY date",
            (ticker,),
        ).fetchall()
        calendars[ticker] = ([r[0] for r in rows], [float(r[1]) for r in rows])
    return calendars


def _entry_and_exits(dates: list[str], disclosure: str, horizons=(30, 90, 180)):
    idx = bisect.bisect_right(dates, disclosure)
    if idx >= len(dates):
        return None, {}
    entry = dates[idx]
    exits = {}
    for h in horizons:
        j = idx + h
        if j < len(dates):
            exits[h] = dates[j]
    return entry, exits


def signals(conn, *, status: str | None = None, direction: str | None = None,
         ticker: str | None = None, politician: str | None = None,
         run_id: str | None = None, today: str | None = None) -> list[dict]:
    """Deduplicated signals enriched with entry/exits and simulated returns."""
    run = run_id or latest_run_id(conn)
    sim = _sim_map(conn, run)
    raw = dedupe_signals(conn)
    politicians = {r[0]: r[1] for r in conn.execute("SELECT id, full_name FROM politicians")}
    tickers = {s["ticker"] for s in raw}
    calendars = _price_calendars(conn, tickers)
    today = today or datetime.date.today().isoformat()
    out = []
    for signal in raw:
        dates, _ = calendars.get(signal["ticker"], ([], []))
        entry_date, exits = _entry_and_exits(dates, signal["disclosure_date"])
        if entry_date is None:
            status_value = "unpriced"
            exits = {}
        elif entry_date > today:
            status_value = "upcoming"
        elif exits and max(exits.values()) >= today:
            status_value = "active"
        elif not exits:
            # Entry has happened, but no exit is yet priced: the
            # position is still open, not closed.
            status_value = "active"
        else:
            status_value = "closed"
        returns = {}
        for horizon in (30, 90, 180):
            sim_row = sim.get((signal["signal_key"], horizon))
            if sim_row:
                returns[horizon] = sim_row
        row = {
            "signal_key": signal["signal_key"],
            "trade_id": signal["trade_id"],
            "politician_id": signal["politician_id"],
            "politician_name": politicians.get(signal["politician_id"], ""),
            "ticker": signal["ticker"],
            "asset_name": signal["asset_name"],
            "trade_date": signal["trade_date"],
            "disclosure_date": signal["disclosure_date"],
            "direction": signal["direction"],
            "entry_date": entry_date or (returns[30]["entry_date"] if returns.get(30) else None),
            "exits": exits,
            "status": status_value,
            "returns": returns,
            "entry_return_30": returns.get(30, {}).get("trade_return"),
            "benchmark_return_30": returns.get(30, {}).get("benchmark_return"),
            "excess_return_30": returns.get(30, {}).get("excess_return"),
        }
        if status and row["status"] != status:
            continue
        if direction and row["direction"] != direction:
            continue
        if ticker and row["ticker"] != ticker:
            continue
        if politician and politician.lower() not in row["politician_name"].lower():
            continue
        out.append(row)
    # Newest disclosed signals first.
    out.sort(key=lambda r: (r["disclosure_date"] or "", r["ticker"]), reverse=True)
    return out


def rankings(conn, horizon: int = 90, min_trades: int = 5, run_id: str | None = None) -> list[dict]:
    from ..simulate import rankings as _rankings

    return _rankings(conn, horizon=horizon, min_trades=min_trades, run_id=run_id)


def politician(conn, politician_id: str) -> dict | None:
    row = conn.execute(
        "SELECT id, branch, full_name, party, state, district, agency FROM politicians WHERE id=?",
        (politician_id,),
    ).fetchone()
    if not row:
        return None
    person = {
        "id": row[0],
        "branch": row[1],
        "full_name": row[2],
        "party": row[3],
        "state": row[4],
        "district": row[5],
        "agency": row[6],
    }
    person["trades"] = [
        dict(r)
        for r in conn.execute(
            "SELECT t.id, t.trade_date, f.disclosure_date, t.direction, t.asset_name,"
            " t.ticker, t.amount_text, t.raw_text FROM trades t"
            " JOIN filings f ON f.id=t.filing_id"
            " WHERE t.politician_id=? ORDER BY t.trade_date DESC LIMIT 200",
            (politician_id,),
        ).fetchall()
    ]
    person["filings"] = [
        dict(r)
        for r in conn.execute(
            "SELECT id, source, filing_type, filing_date, disclosure_date, filing_url"
            " FROM filings WHERE politician_id=? ORDER BY disclosure_date DESC",
            (politician_id,),
        ).fetchall()
    ]
    return person


def filings(conn, limit: int = 100) -> list[dict]:
    rows = conn.execute(
        "SELECT f.id, f.source, f.filing_type, f.filing_date, f.disclosure_date, f.filing_url,"
        " p.id AS politician_id, p.full_name, p.branch,"
        " (SELECT COUNT(*) FROM trades t WHERE t.filing_id=f.id) AS trade_count"
        " FROM filings f JOIN politicians p ON p.id=f.politician_id"
        " ORDER BY f.disclosure_date DESC, f.filing_date DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def filing_detail(conn, filing_id: str) -> dict | None:
    row = conn.execute(
        "SELECT f.id, f.source, f.filing_type, f.filing_date, f.disclosure_date, f.filing_url,"
        " p.id AS politician_id, p.full_name, p.branch FROM filings f"
        " JOIN politicians p ON p.id=f.politician_id WHERE f.id=?",
        (filing_id,),
    ).fetchone()
    if not row:
        return None
    detail = dict(row)
    detail["trades"] = [
        dict(r)
        for r in conn.execute(
            "SELECT id, source_trade_index, trade_date, notification_date, direction,"
            " asset_name, ticker, asset_type, owner, amount_text, resolve_confidence"
            " FROM trades WHERE filing_id=? ORDER BY source_trade_index",
            (filing_id,),
        ).fetchall()
    ]
    return detail
