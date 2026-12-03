"""Simulate copying trades from the public disclosure date.

Rule (single, deliberately simple):
- Entry: adjusted close of the first trading day strictly after the
  `disclosure_date` of the earliest filing that disclosed the signal.
  Never the close of the disclosure date itself (a filing filed during
  that day cannot be traded at that close without lookahead).
- Exit: adjusted close N trading days after entry, N in 30, 90, 180.
- Price: Yahoo adjusted close for the signal ticker and for SPY.
- Direction: BUY is long, SELL is short (negative of a sale is shown);
  EXCHANGE is not simulated. Trades with no ticker are not simulated.
- Weighting: equal weight per signal. Politician mean = mean of its
  simulated signal returns; benchmark mean = mean of SPY returns over
  the same entry/exit windows for those signals. Excess = mean minus
  benchmark mean.
- Dedupe: one signal per (politician, ticker, trade_date, direction).
  Disclosure is the earliest across grouped filings because that is
  when the information first became public.
- Cash-like assets (money-market funds etc) are excluded.
"""
from __future__ import annotations

import hashlib

from . import db
from .config import Settings

_CASH_TERMS = ("money market", "money-market", "moneymarket", "cash reserves", "upromise")

def _is_cash_like(asset: str) -> bool:
    lowered = asset.lower()
    return any(term in lowered for term in _CASH_TERMS)


def dedupe_signals(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT t.id, t.politician_id, t.ticker, t.trade_date, t.direction,"
        " t.asset_name, MIN(f.disclosure_date) AS disclosure_date"
        " FROM trades t JOIN filings f ON f.id=t.filing_id"
        " WHERE t.ticker IS NOT NULL AND t.direction IN ('BUY','SELL')"
        " AND t.trade_date IS NOT NULL"
        " GROUP BY t.politician_id, t.ticker, t.trade_date, t.direction"
        " ORDER BY t.politician_id, t.trade_date"
    ).fetchall()
    signals: list[dict] = []
    for row in rows:
        asset = row["asset_name"]
        if _is_cash_like(asset):
            continue
        signal_key = hashlib.sha256(
            f"{row['politician_id']}|{row['ticker']}|{row['trade_date']}|{row['direction']}".encode()
        ).hexdigest()[:16]
        signals.append(
            {
                "signal_key": signal_key,
                "trade_id": row["id"],
                "politician_id": row["politician_id"],
                "ticker": row["ticker"],
                "trade_date": row["trade_date"],
                "direction": row["direction"],
                "asset_name": asset,
                "disclosure_date": row["disclosure_date"],
            }
        )
    return signals


def _price_calendar(conn, ticker: str) -> tuple[list[str], list[float]]:
    rows = conn.execute(
        "SELECT date, adj_close FROM prices WHERE ticker=? AND adj_close IS NOT NULL"
        " ORDER BY date",
        (ticker,),
    ).fetchall()
    return [r[0] for r in rows], [float(r[1]) for r in rows]


def _benchmark_price(dates: list[str], prices: list[float], target: str) -> float | None:
    """Price on `target`, or the most recent prior trading day."""
    import bisect

    idx = bisect.bisect_right(dates, target) - 1
    if idx < 0:
        return None
    return prices[idx]


def _returns(entry: float, exit_: float, direction: str) -> float:
    if direction == "BUY":
        return exit_ / entry - 1.0
    return entry / exit_ - 1.0


def simulate(settings: Settings, *, horizons: list[int] | None = None, label: str | None = None) -> dict:
    horizons = horizons or [30, 90, 180]
    conn = db.connect(settings)
    db.init_db(conn)
    run_id = db.create_simulation_run(
        conn,
        run_label=label or f"next-day-{','.join(str(h) for h in horizons)}",
        entry_rule="next_trading_day_close",
        horizons=horizons,
        weighting="equal",
    )
    signals = dedupe_signals(conn)
    calendars = {}
    for ticker in {s["ticker"] for s in signals} | {"SPY"}:
        calendars[ticker] = _price_calendar(conn, ticker)
    benchmark_dates, benchmark_prices = calendars["SPY"]
    signals_simulated = 0
    rows_simulated = 0
    per_politician: dict[tuple[str, int], list[tuple[float, float]]] = {}
    for signal in signals:
        dates, prices = calendars.get(signal["ticker"], ([], []))
        if not dates:
            continue
        entry_idx = None
        for i, date_ in enumerate(dates):
            if date_ > signal["disclosure_date"]:
                entry_idx = i
                break
        if entry_idx is None:
            continue
        entry_date = dates[entry_idx]
        entry_price = prices[entry_idx]
        benchmark_entry = _benchmark_price(benchmark_dates, benchmark_prices, entry_date)
        if benchmark_entry is None:
            continue
        simulated_this_signal = False
        for horizon in horizons:
            exit_idx = entry_idx + horizon
            if exit_idx >= len(dates):
                continue
            exit_date = dates[exit_idx]
            exit_price = prices[exit_idx]
            benchmark_exit = _benchmark_price(benchmark_dates, benchmark_prices, exit_date)
            if benchmark_exit is None:
                continue
            trade_return = _returns(entry_price, exit_price, signal["direction"])
            benchmark_return = (_returns(benchmark_entry, benchmark_exit, "BUY"))
            excess = trade_return - benchmark_return
            db.add_trade_simulation(
                conn,
                run_id=run_id,
                trade_id=signal["trade_id"],
                signal_key=signal["signal_key"],
                politician_id=signal["politician_id"],
                ticker=signal["ticker"],
                entry_date=entry_date,
                exit_date=exit_date,
                horizon=horizon,
                entry_price=entry_price,
                exit_price=exit_price,
                trade_return=trade_return,
                benchmark_return=benchmark_return,
                excess_return=excess,
            )
            rows_simulated += 1
            simulated_this_signal = True
            key = (signal["politician_id"], horizon)
            per_politician.setdefault(key, []).append((trade_return, benchmark_return))
        if simulated_this_signal:
            signals_simulated += 1
    for (politician_id, horizon), values in per_politician.items():
        mean_return = sum(v[0] for v in values) / len(values)
        bench_mean = sum(v[1] for v in values) / len(values)
        win = sum(1 for v in values if v[0] > 0) / len(values)
        db.add_politician_simulation(
            conn,
            run_id=run_id,
            politician_id=politician_id,
            horizon=horizon,
            trades_count=len(values),
            mean_return=mean_return,
            benchmark_mean=bench_mean,
            excess_mean=mean_return - bench_mean,
            win_rate=win,
        )
    conn.commit()
    conn.close()
    return {
        "simulation_run_id": run_id,
        "signals_seen": len(signals),
        "signals_with_prices": signals_simulated,
        "trade_simulations": rows_simulated,
        "horizons": horizons,
        "entry_rule": "next_trading_day_close",
    }


def latest_run_id(conn) -> str | None:
    row = conn.execute(
        "SELECT id FROM simulation_runs ORDER BY created_at DESC, rowid DESC LIMIT 1"
    ).fetchone()
    return row[0] if row else None


def rankings(conn, *, horizon: int = 90, min_trades: int = 5, run_id: str | None = None) -> list[dict]:
    """Rank politicians by excess return for the latest (or given) run."""
    run = run_id or latest_run_id(conn)
    if run is None:
        return []
    rows = conn.execute(
        "SELECT p.id, p.full_name, p.branch, p.state, p.district, p.agency, "
        "ps.trades_count, ps.mean_return, ps.benchmark_mean_return, "
        "ps.excess_mean_return, ps.win_rate "
        "FROM politician_simulations ps JOIN politicians p ON p.id=ps.politician_id "
        "WHERE ps.simulation_run_id=? AND ps.horizon_days=? AND ps.trades_count>=? "
        "ORDER BY ps.excess_mean_return DESC",
        (run, horizon, min_trades),
    ).fetchall()
    return [
        {
            "politician_id": r[0],
            "full_name": r[1],
            "branch": r[2],
            "state": r[3],
            "district": r[4],
            "agency": r[5],
            "trades_count": r[6],
            "mean_return": r[7],
            "benchmark_mean_return": r[8],
            "excess_mean_return": r[9],
            "win_rate": r[10],
        }
        for r in rows
    ]
