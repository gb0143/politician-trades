from __future__ import annotations

import argparse
import json
import sys

from . import db
from .config import load
from .ingest import ingest_house, ingest_oge, ingest_senate
from .prices import load_prices
from .simulate import rankings, simulate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="politrader", description="Track politician trades, disclosure date vs trade date."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Create and migrate the SQLite database.")
    sub.add_parser("status", help="Show row counts per table.")

    house = sub.add_parser("ingest-house", help="Ingest House Clerk PTR filings.")
    house.add_argument("--year", type=int, default=2025)
    house.add_argument("--limit", type=int, default=None)
    house.add_argument("--last-name", default=None)

    senate = sub.add_parser("ingest-senate", help="Ingest Senate eFD PTR/annual filings.")
    senate.add_argument("--last-name", default=None)
    senate.add_argument("--limit", type=int, default=None)

    oge = sub.add_parser("ingest-oge", help="Ingest OGE 278-T transaction reports.")
    oge.add_argument("--name", default=None)
    oge.add_argument("--limit", type=int, default=None)

    trades = sub.add_parser("list-trades", help="List recent trades as JSON.")
    trades.add_argument("--limit", type=int, default=20)

    prices = sub.add_parser("prices", help="Load adjusted prices for trade tickers plus SPY.")
    prices.add_argument("--start", default=None, help="Start date YYYY-MM-DD; default is earliest filing disclosure date.")
    prices.add_argument("--end", default=None, help="End date YYYY-MM-DD; default is today.")

    simulate_p = sub.add_parser("simulate", help="Simulate copying trades from the public disclosure date.")
    simulate_p.add_argument("--label", default=None)
    simulate_p.add_argument("--horizons", default="30,90,180", help="Comma-separated horizons in trading days.")

    rank = sub.add_parser("rank", help="Rank politicians by excess return from the latest simulation run.")
    rank.add_argument("--horizon", type=int, default=90)
    rank.add_argument("--min-trades", type=int, default=5)
    rank.add_argument("--run-id", default=None)

    serve = sub.add_parser("serve", help="Start the web app.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)

    sub.add_parser("export", help="Generate a static site into docs/ for GitHub Pages.")

    args = parser.parse_args(argv)
    settings = load()
    if args.command == "init-db":
        conn = db.connect(settings)
        db.init_db(conn)
        conn.close()
        print(f"initialized {settings.db_path}")
        return 0
    if args.command == "status":
        conn = db.connect(settings)
        db.init_db(conn)
        print(json.dumps(db.counts(conn), indent=2))
        conn.close()
        return 0
    if args.command == "ingest-house":
        print(json.dumps(ingest_house(settings, year=args.year, limit=args.limit, last_name=args.last_name), indent=2))
        return 0
    if args.command == "ingest-senate":
        print(json.dumps(ingest_senate(settings, last_name=args.last_name, limit=args.limit), indent=2))
        return 0
    if args.command == "ingest-oge":
        print(json.dumps(ingest_oge(settings, name=args.name, limit=args.limit), indent=2))
        return 0
    if args.command == "export":
        from .export import export_site

        count = export_site()
        print(f"exported {count} pages to docs/")
        return 0
    if args.command == "serve":
        import uvicorn

        from .app.main import app

        uvicorn.run(app, host=args.host, port=args.port)
        return 0
    if args.command == "prices":
        print(json.dumps(load_prices(settings, start=args.start, end=args.end), indent=2))
        return 0
    if args.command == "simulate":
        horizons = [int(h) for h in args.horizons.split(",") if h.strip()]
        print(json.dumps(simulate(settings, horizons=horizons, label=args.label), indent=2))
        return 0
    if args.command == "rank":
        conn = db.connect(settings)
        db.init_db(conn)
        rows = rankings(conn, horizon=args.horizon, min_trades=args.min_trades, run_id=args.run_id)
        print(json.dumps(rows, indent=2))
        conn.close()
        return 0
    if args.command == "list-trades":
        conn = db.connect(settings)
        db.init_db(conn)
        rows = conn.execute(
            "SELECT t.trade_date, f.disclosure_date, p.full_name, p.branch, t.direction,"
            " t.asset_name, t.ticker, t.amount_text FROM trades t"
            " JOIN politicians p ON p.id=t.politician_id"
            " JOIN filings f ON f.id=t.filing_id"
            " ORDER BY t.trade_date DESC LIMIT ?",
            (args.limit,),
        ).fetchall()
        print(json.dumps([dict(r) for r in rows], indent=2))
        conn.close()
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
