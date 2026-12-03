from __future__ import annotations

import hashlib

from .config import Settings
from . import db
from .http import session as make_session
from .models import FilingInfo
from .sources import house, oge, senate


def _save_raw(settings: Settings, sub: str, name: str, data: bytes) -> str:
    directory = settings.raw_dir / sub
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(data)
    return str(path)


def ingest_house(
    settings: Settings,
    *,
    year: int = 2025,
    limit: int | None = None,
    last_name: str | None = None,
) -> dict:
    conn = db.connect(settings)
    conn.rollback()
    conn.execute("PRAGMA foreign_keys=ON")
    db.init_db(conn)
    run_id = None
    errors = 0
    filings_seen = filings_new = trades_seen = trades_new = 0
    sess = make_session(settings)
    rows = house.load_house_index(year, sess, settings)
    ptr_rows = [r for r in rows if r.filing_type == "P"]
    if last_name:
        ptr_rows = [r for r in ptr_rows if last_name.lower() in r.last.lower()]
    if limit:
        ptr_rows = ptr_rows[:limit]
    run_id = db.start_ingest_run(conn, "house_clerk", {"year": year, "limit": limit, "last_name": last_name})
    for row in ptr_rows:
        filings_seen += 1
        try:
            pdf = house.fetch_house_ptr(row.doc_id, year, sess, settings)
            raw_path = None
            if settings.raw_dir:
                raw_path = _save_raw(settings, f"house/{year}", f"{row.doc_id}.pdf", pdf)
            pid = db.upsert_politician(conn, house.politician_for(row))
            filing = house.filing_for(row, pdf)
            filing.raw_path = raw_path
            filing.source_hash = hashlib.sha256(pdf).hexdigest()
            fid, is_new = db.upsert_filing(conn, pid, filing)
            trades = house.parse_house_ptr(pdf)
            seen, new = db.insert_trades(conn, fid, pid, trades)
            conn.commit()
            filings_new += 1 if is_new else 0
            trades_seen += seen
            trades_new += new
        except Exception as exc:  # noqa: BLE001 - record and continue on bad rows
            errors += 1
            print(f"[error] house {row.doc_id}: {exc}")
            conn.rollback()
    db.finish_ingest_run(
        conn,
        run_id,
        filings_seen=filings_seen,
        filings_new=filings_new,
        trades_seen=trades_seen,
        trades_new=trades_new,
        errors=errors,
    )
    conn.close()
    return {
        "source": "house_clerk",
        "filings_seen": filings_seen,
        "filings_new": filings_new,
        "trades_seen": trades_seen,
        "trades_new": trades_new,
        "errors": errors,
    }


def ingest_senate(
    settings: Settings,
    *,
    last_name: str | None = None,
    limit: int | None = None,
) -> dict:
    conn = db.connect(settings)
    db.init_db(conn)
    conn.execute("PRAGMA foreign_keys=ON")
    run_id = db.start_ingest_run(conn, "senate_efd", {"last_name": last_name, "limit": limit})
    errors = filings_seen = filings_new = trades_seen = trades_new = 0
    sess = make_session(settings)
    ses = senate.agreed_session(sess, settings)
    rows = senate.search_reports(ses, settings, last_name=last_name, limit=limit)
    for row in rows:
        filings_seen += 1
        try:
            html = senate.fetch_report_html(ses, settings, row["href"])
            pid = db.upsert_politician(conn, senate.politician_for(row))
            filing = senate.filing_for(row)
            fid, is_new = db.upsert_filing(conn, pid, filing)
            trades = senate.parse_senate_report(html)
            seen, new = db.insert_trades(conn, fid, pid, trades)
            conn.commit()
            filings_new += 1 if is_new else 0
            trades_seen += seen
            trades_new += new
        except Exception as exc:  # noqa: BLE001
            errors += 1
            print(f"[error] senate {row['href']}: {exc}")
            conn.rollback()
    db.finish_ingest_run(
        conn,
        run_id,
        filings_seen=filings_seen,
        filings_new=filings_new,
        trades_seen=trades_seen,
        trades_new=trades_new,
        errors=errors,
    )
    conn.close()
    return {
        "source": "senate_efd",
        "filings_seen": filings_seen,
        "filings_new": filings_new,
        "trades_seen": trades_seen,
        "trades_new": trades_new,
        "errors": errors,
    }


def ingest_oge(
    settings: Settings,
    *,
    name: str | None = None,
    limit: int | None = None,
) -> dict:
    conn = db.connect(settings)
    db.init_db(conn)
    run_id = db.start_ingest_run(conn, "oge", {"name": name, "limit": limit})
    errors = filings_seen = filings_new = trades_seen = trades_new = requests_seen = 0
    sess = make_session(settings)
    rows = oge.list_oge_rows(sess, settings, search=name, limit=limit)
    for item in rows:
        kind = oge.classify_row(item)
        if kind == "request":
            requests_seen += 1
            pid = db.upsert_politician(conn, oge.politician_for(item))
            db.upsert_document_request(
                conn,
                request_key=oge.request_key(item),
                politician_id=pid,
                official_name=item.get("name", ""),
                agency=item.get("agency"),
                title=item.get("title"),
                document_type="278 Transaction",
                doc_date=oge._iso_date(item.get("docDate")),
                request_form_url=None,
            )
            conn.commit()
            continue
        if kind != "direct":
            continue
        filings_seen += 1
        try:
            url = oge.direct_pdf_url(item)
            resp = sess.get(url, timeout=settings.http_timeout)
            resp.raise_for_status()
            if not resp.headers.get("content-type", "").startswith("application/pdf"):
                continue
            pid = db.upsert_politician(conn, oge.politician_for(item))
            filing = FilingInfo(
                source="oge",
                source_doc_id=oge.direct_filing_key(item),
                filing_type="periodic",
                filing_date=oge._iso_date(item.get("docDate")),
                disclosure_date=oge._iso_date(item.get("docDate")) or "",
                filing_url=url,
            )
            fid, is_new = db.upsert_filing(conn, pid, filing)
            trades = oge.parse_oge_278t(resp.content)
            seen, new = db.insert_trades(conn, fid, pid, trades)
            conn.commit()
            filings_new += 1 if is_new else 0
            trades_seen += seen
            trades_new += new
        except Exception as exc:  # noqa: BLE001
            errors += 1
            print(f"[error] oge {item.get('name')}: {exc}")
            conn.rollback()
    db.finish_ingest_run(
        conn,
        run_id,
        filings_seen=filings_seen,
        filings_new=filings_new,
        trades_seen=trades_seen,
        trades_new=trades_new,
        errors=errors,
        notes=f"document_requests_seen={requests_seen}",
    )
    conn.close()
    return {
        "source": "oge",
        "filings_seen": filings_seen,
        "filings_new": filings_new,
        "trades_seen": trades_seen,
        "trades_new": trades_new,
        "errors": errors,
        "document_requests_seen": requests_seen,
    }
