"""Generate a static GitHub Pages site into docs/.

Renders the same pages the FastAPI app serves, plus copies the CSS.
Run with the test client so the export is reproducible without a server.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from .app.main import app
from .config import load


def export_site(out: Path | None = None) -> int:
    root = Path(__file__).resolve().parent.parent
    docs = out or root / "docs"
    if docs.exists():
        shutil.rmtree(docs)
    docs.mkdir(parents=True)
    # Copy static assets
    shutil.copytree(root / "politrader" / "app" / "static", docs / "static")
    docs.joinpath(".nojekyll").write_text("")
    client = TestClient(app)
    # Pages to render: (route, path under docs)
    pages = [
        ("/", "index.html"),
        ("/rankings?horizon=90&min_trades=5", "rankings/index.html"),
        ("/rankings?horizon=30&min_trades=5", "rankings-30/index.html"),
        ("/rankings?horizon=180&min_trades=5", "rankings-180/index.html"),
        ("/signals", "signals/index.html"),
        ("/filings", "filings/index.html"),
    ]
    # Collect politician and filing ids from the database-level API
    # (use the app's own data functions via HTTP endpoints)
    from . import db
    from .config import load as _load

    conn = db.connect(_load())
    try:
        politicians = [r[0] for r in conn.execute("SELECT id FROM politicians")]
        filings = [r[0] for r in conn.execute("SELECT id FROM filings")]
    finally:
        conn.close()
    for pid in politicians:
        pages.append((f"/politicians/{pid}", f"politicians/{pid}/index.html"))
    for fid in filings:
        pages.append((f"/filings/{fid}", f"filings/{fid}/index.html"))
    count = 0
    for route, rel in pages:
        resp = client.get(route)
        if resp.status_code != 200:
            print(f"[warn] {route} returned {resp.status_code}")
            continue
        target = docs / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(resp.text, encoding="utf-8")
        count += 1
    # API copies for client-side use
    api_dir = docs / "api"
    api_dir.mkdir(exist_ok=True)
    for route, rel in [
        ("/api/rankings?horizon=90&min_trades=1", "rankings.json"),
        ("/api/signals", "signals.json"),
        ("/api/health", "health.json"),
    ]:
        resp = client.get(route)
        if resp.status_code == 200:
            api_dir.joinpath(rel).write_bytes(resp.content)
            count += 1
    return count
