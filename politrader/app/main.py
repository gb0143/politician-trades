"""Web app: trades, disclosure dates, and simulation rankings."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from .. import db
from ..config import load
from ..simulate import latest_run_id
from . import data

BASE = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=BASE / "templates")
app = FastAPI(title="Politrader", description="Track politician trades: trade date vs disclosure date, with simulation results. This is not investment advice.")
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


def _conn():
    settings = load()
    conn = db.connect(settings)
    db.init_db(conn)
    return conn


def _ctx(request):
    return {"request": request, "base_path": load().base_path}


def _today_str() -> str:
    import datetime

    return datetime.date.today().isoformat()


@app.get("/api/health")
def health():
    conn = _conn()
    try:
        return {"ok": True, "counts": db.counts(conn)}
    finally:
        conn.close()


@app.get("/api/rankings")
def api_rankings(horizon: int = 90, min_trades: int = 5):
    conn = _conn()
    try:
        return data.rankings(conn, horizon=horizon, min_trades=min_trades)
    finally:
        conn.close()


@app.get("/api/signals")
def api_signals(status: str | None = None, direction: str | None = None, ticker: str | None = None, politician: str | None = None):
    conn = _conn()
    try:
        return data.signals(conn, status=status, direction=direction, ticker=ticker, politician=politician)
    finally:
        conn.close()


@app.get("/api/trades")
def api_trades(limit: int = 50):
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT t.id, t.trade_date, f.disclosure_date, p.full_name, p.branch, p.id AS politician_id,"
            " t.direction, t.asset_name, t.ticker, t.amount_text, t.amount_low, t.amount_high"
            " FROM trades t JOIN politicians p ON p.id=t.politician_id"
            " JOIN filings f ON f.id=t.filing_id"
            " ORDER BY t.trade_date DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    conn = _conn()
    try:
        counts = db.counts(conn)
        top = data.rankings(conn, horizon=90, min_trades=5)
        signals = data.signals(conn)
        upcoming = [s for s in signals if s["status"] == "upcoming"]
        active = [s for s in signals if s["status"] == "active"]
        recent = data.filings(conn, limit=10)
        trades_recent = conn.execute(
            "SELECT t.trade_date, f.disclosure_date, p.full_name, p.branch, t.direction,"
            " t.asset_name, t.ticker, t.amount_text FROM trades t"
            " JOIN politicians p ON p.id=t.politician_id JOIN filings f ON f.id=t.filing_id"
            " ORDER BY t.trade_date DESC LIMIT 15"
        ).fetchall()
        return templates.TemplateResponse(request, "index.html", {**_ctx(request), 
            "counts": counts, "top": top, "upcoming": upcoming, "active": active,
            "recent": recent, "trades": [dict(r) for r in trades_recent],
        })
    finally:
        conn.close()


@app.get("/rankings", response_class=HTMLResponse)
def rankings_page(request: Request, horizon: int = 90, min_trades: int = 5):
    conn = _conn()
    try:
        rows = data.rankings(conn, horizon=horizon, min_trades=min_trades)
        all_horizons = {h: data.rankings(conn, horizon=h, min_trades=1) for h in (30, 90, 180)}
        run = latest_run_id(conn)
        return templates.TemplateResponse(request, "rankings.html", {**_ctx(request), 
            "rows": rows, "horizon": horizon, "min_trades": min_trades, "run_id": run,
            "all_horizons": all_horizons,
        })
    finally:
        conn.close()


@app.get("/signals", response_class=HTMLResponse)
def signals_page(request: Request, status: str | None = None, direction: str | None = None, ticker: str | None = None, politician: str | None = None):
    conn = _conn()
    try:
        rows = data.signals(conn, status=status, direction=direction, ticker=ticker, politician=politician)
        return templates.TemplateResponse(request, "signals.html", {**_ctx(request), 
            "rows": rows, "status": status, "direction": direction, "ticker": ticker, "politician": politician,
        })
    finally:
        conn.close()


@app.get("/politicians/{politician_id}", response_class=HTMLResponse)
def politician_page(request: Request, politician_id: str):
    conn = _conn()
    try:
        person = data.politician(conn, politician_id)
        if not person:
            raise HTTPException(404, "politician not found")
        rankings_rows = []
        for horizon in (30, 90, 180):
            for row in data.rankings(conn, horizon=horizon, min_trades=1):
                if row["politician_id"] == politician_id:
                    rankings_rows.append({"horizon": horizon, **row})
        signals = [s for s in data.signals(conn) if s["politician_id"] == politician_id]
        return templates.TemplateResponse(request, "politician.html", {**_ctx(request), 
            "person": person, "rankings": rankings_rows, "signals": signals,
        })
    finally:
        conn.close()


@app.get("/filings", response_class=HTMLResponse)
def filings_page(request: Request):
    conn = _conn()
    try:
        return templates.TemplateResponse(request, "filings.html", {**_ctx(request), "rows": data.filings(conn)})
    finally:
        conn.close()


@app.get("/filings/{filing_id}", response_class=HTMLResponse)
def filing_page(request: Request, filing_id: str):
    conn = _conn()
    try:
        detail = data.filing_detail(conn, filing_id)
        if not detail:
            raise HTTPException(404, "filing not found")
        return templates.TemplateResponse(request, "filing.html", {**_ctx(request), "filing": detail})
    finally:
        conn.close()
