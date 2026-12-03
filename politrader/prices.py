"""Adjusted daily prices from Yahoo Finance chart data.

Yahoo v8 chart response: timestamps, quote OHLCV and `adjclose`. A
price date is the Yahoo trading date for that bar, computed from its
timestamp and the exchange offset in the response.
"""
from __future__ import annotations

import datetime
import re

import requests

from .config import Settings
from . import db
from .http import session as make_session

_BENCHMARK = "SPY"
_TICKER_RE = re.compile(r"^[A-Z][A-Z0-9.\-]{0,9}$")


def parse_chart(payload: dict, ticker: str) -> list[tuple]:
    result = payload.get("chart", {}).get("result")
    if not result:
        error = payload.get("chart", {}).get("error", {})
        raise ValueError(f"Yahoo: no result for {ticker}: {error}")
    result = result[0]
    timestamps = result.get("timestamp") or []
    quote = (result.get("indicators", {}).get("quote") or [{}])[0]
    adj = (result.get("indicators", {}).get("adjclose") or [{}])[0].get("adjclose") or []
    offset = result.get("meta", {}).get("gmtoffset", 0) or 0
    rows: list[tuple] = []
    for i, ts in enumerate(timestamps):
        close = quote.get("close", [])[i] if i < len(quote.get("close", [])) else None
        adj_close = adj[i] if i < len(adj) else None
        if close is None and adj_close is None:
            continue
        trading_date = datetime.datetime.fromtimestamp(
            ts + offset, tz=datetime.timezone.utc
        ).date().isoformat()
        rows.append(
            (
                ticker,
                trading_date,
                _f(quote.get("open", [])[i]) if i < len(quote.get("open", [])) else None,
                _f(quote.get("high", [])[i]) if i < len(quote.get("high", [])) else None,
                _f(quote.get("low", [])[i]) if i < len(quote.get("low", [])) else None,
                _f(close),
                _f(adj_close if adj_close is not None else close),
                _to_int(quote.get("volume", [])[i]) if i < len(quote.get("volume", [])) else None,
                "yahoo",
            )
        )
    return rows


def _f(value) -> float | None:
    if value is None:
        return None
    return float(value)


def _to_int(value) -> int | None:
    if value is None:
        return None
    return int(value)


def _epoch(date: str) -> int:
    return int(datetime.datetime.strptime(date, "%Y-%m-%d").replace(
        tzinfo=datetime.timezone.utc
    ).timestamp())


def fetch_chart(session: requests.Session, ticker: str, *, start: str, end: str,
                settings: Settings) -> list[tuple]:
    period1 = _epoch(start)
    period2 = _epoch(end) + 86400
    url = (
        f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
        f"?interval=1d&period1={period1}&period2={period2}&events=div,split"
    )
    resp = session.get(url, timeout=settings.http_timeout)
    resp.raise_for_status()
    return parse_chart(resp.json(), ticker)


def load_prices(settings: Settings, *, start: str | None = None, end: str | None = None) -> dict:
    conn = db.connect(settings)
    db.init_db(conn)
    query = "SELECT DISTINCT ticker FROM trades WHERE ticker IS NOT NULL"
    tickers = [row[0] for row in conn.execute(query).fetchall()]
    tickers = [t for t in tickers if _TICKER_RE.match(t)]
    tickers = sorted(set(tickers + [_BENCHMARK]))
    if start is None:
        row = conn.execute("SELECT MIN(disclosure_date) FROM filings").fetchone()
        start = row[0] if row and row[0] else "2021-01-01"
    if end is None:
        end = datetime.date.today().isoformat()
    session = make_session(settings)
    errors = 0
    rows_added = 0
    skipped = 0
    for ticker in tickers:
        try:
            rows = fetch_chart(session, ticker, start=start, end=end, settings=settings)
            added = db.upsert_prices(conn, rows)
            rows_added += added
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            errors += 1
            skipped += 1
            print(f"[error] prices {ticker}: {exc}")
    conn.close()
    return {
        "tickers": len(tickers),
        "prices_new": rows_added,
        "errors": errors,
        "start": start,
        "end": end,
    }
