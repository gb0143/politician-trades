"""Senate eFD periodic and annual transaction reports.

Flow: agree to the prohibition notice (POST to /search/home/ with a
CSRF token), then POST to /search/report/data/ as a DataTables query.
The server ignores the report-type filter, so the client keeps only
/view/ptr/ and /view/annual/ reports. Annual reports are parsed from
their transaction tables only (other tables are assets/liabilities).
"""
from __future__ import annotations

import re
from html.parser import HTMLParser

import requests

from ..amounts import parse_bounds
from ..config import Settings
from ..models import FilingInfo, Politician, TradeInfo
from .house import parse_date

_HREF_RE = re.compile(r'href="([^"]+)"')
_TEXT_RE = re.compile(r"<[^>]+>")


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tables: list[list[list[str]]] = []
        self._cur: list[list[str]] | None = None
        self._row: list[str] | None = None
        self._cell: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._cur = []
        elif tag == "tr" and self._cur is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = ""

    def handle_data(self, data):
        if self._cell is not None:
            self._cell += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append(" ".join(self._cell.split()))
            self._cell = None
        elif tag == "tr" and self._cur is not None and self._row is not None:
            self._cur.append(self._row)
            self._row = None
        elif tag == "table" and self._cur is not None:
            self.tables.append(self._cur)
            self._cur = None


def parse_tables(html: str) -> list[list[list[str]]]:
    parser = _TableParser()
    parser.feed(html)
    return parser.tables


def _heading_index(header: list[str], wanted: list[str]) -> int:
    for i, cell in enumerate(header):
        if cell.strip().lower() in wanted:
            return i
    return -1


def parse_senate_report(html: str) -> list[TradeInfo]:
    trades: list[TradeInfo] = []
    index = 0
    for table in parse_tables(html):
        if not table:
            continue
        header_idx = -1
        header: list[str] = []
        for i, row in enumerate(table):
            joined = " ".join(row).lower()
            if "transaction date" in joined and "asset name" in joined:
                header_idx, header = i, row
                break
        if header_idx < 0:
            continue
        date_i = _heading_index(header, ["transaction date"])
        owner_i = _heading_index(header, ["owner"])
        ticker_i = _heading_index(header, ["ticker"])
        asset_i = _heading_index(header, ["asset name"])
        type_i = _heading_index(header, ["type", "transaction type"])
        amount_i = _heading_index(header, ["amount"])
        if -1 in (date_i, asset_i, type_i, amount_i):
            continue
        for row in table[header_idx + 1 :]:
            def cell(i: int) -> str:
                return row[i].strip() if i < len(row) else ""

            trade_date = parse_date(cell(date_i))
            amount_text = cell(amount_i)
            low, high = parse_bounds(amount_text) if amount_text else (None, None)
            type_text = cell(type_i).lower()
            if "purchase" in type_text:
                direction = "BUY"
            elif "sale" in type_text or "sell" in type_text:
                direction = "SELL"
            elif "exchange" in type_text:
                direction = "EXCHANGE"
            else:
                direction = None
            asset = cell(asset_i)
            ticker = cell(ticker_i) or None
            if ticker and not re.fullmatch(r"[A-Z0-9]{1,5}", ticker):
                ticker = None
            trades.append(
                TradeInfo(
                    source_trade_index=index,
                    asset_name=asset,
                    direction=direction,
                    trade_date=trade_date,
                    ticker=ticker,
                    owner=cell(owner_i) or None,
                    amount_text=amount_text or None,
                    amount_low=low,
                    amount_high=high,
                    raw_text=" | ".join(c for c in row if c.strip()),
                    resolve_confidence="official" if ticker else "unresolved",
                )
            )
            index += 1
    return trades


def agreed_session(session: requests.Session, settings: Settings) -> requests.Session:
    resp = session.get(
        f"{settings.senate_base}/search/home/", timeout=settings.http_timeout
    )
    resp.raise_for_status()
    match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', resp.text)
    if not match:
        raise ValueError("senate: CSRF token not found on agreement page")
    agree = session.post(
        f"{settings.senate_base}/search/home/",
        data={"csrfmiddlewaretoken": match.group(1), "prohibition_agreement": "1"},
        timeout=settings.http_timeout,
        headers={"Referer": f"{settings.senate_base}/search/home/"},
    )
    agree.raise_for_status()
    return session


def search_reports(
    session: requests.Session,
    settings: Settings,
    *,
    last_name: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    """Return filtered rows [first, last, display, link_html, filed_date]."""
    token = session.cookies.get("csrftoken")
    rows: list[dict] = []
    start = 0
    page_size = 100
    while True:
        payload = {
            "draw": 1,
            "start": start,
            "length": page_size,
            "report_types[]": "11",
            "senator_id": "",
            "first_name": "",
            "last_name": last_name or "",
        }
        resp = session.post(
            f"{settings.senate_base}/search/report/data/",
            data=payload,
            timeout=settings.http_timeout,
            headers={
                "Referer": f"{settings.senate_base}/search/",
                "X-Requested-With": "XMLHttpRequest",
                "X-CSRFToken": token or "",
            },
        )
        resp.raise_for_status()
        body = resp.json()
        data = body.get("data") or []
        total = int(body.get("recordsFiltered", len(data)))
        for row in data:
            if len(row) < 5:
                continue
            first, last, display, link_html, filed = row[:5]
            href_match = _HREF_RE.search(link_html)
            href = href_match.group(1) if href_match else ""
            text = _TEXT_RE.sub("", link_html).strip()
            if "/view/ptr/" not in href and "/view/annual/" not in href:
                continue
            if last_name and last_name.lower() not in (last or "").lower():
                continue
            rows.append(
                {
                    "first": first,
                    "last": last,
                    "display": display,
                    "href": href,
                    "link_text": text,
                    "filed": filed,
                }
            )
            if limit is not None and len(rows) >= limit:
                return rows
        if start + page_size >= total or not data:
            break
        start += page_size
    return rows


def fetch_report_html(
    session: requests.Session, settings: Settings, href: str
) -> str:
    url = href if href.startswith("http") else f"{settings.senate_base}{href}"
    resp = session.get(
        url,
        timeout=settings.http_timeout,
        headers={"Referer": f"{settings.senate_base}/search/"},
    )
    resp.raise_for_status()
    return resp.text


def politician_for(row: dict) -> Politician:
    full = f"{row['first']} {row['last']}".strip()
    return Politician(
        branch="senate",
        full_name=full,
        first_name=row["first"],
        last_name=row["last"],
        source_key=f"senate:{row['last'].lower()}-{row['first'].lower()}",
    )


def filing_for(row: dict) -> FilingInfo:
    filing_type = "periodic" if "/view/ptr/" in row["href"] else "annual"
    filed = parse_date(row["filed"])
    doc_uuid = row["href"].rstrip("/").split("/")[-1]
    return FilingInfo(
        source="senate_efd",
        source_doc_id=doc_uuid,
        filing_type=filing_type,
        filing_date=filed,
        disclosure_date=filed or "",
        filing_url=f"https://efdsearch.senate.gov{row['href']}",
    )
