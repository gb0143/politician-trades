"""House Clerk periodic transaction reports.

Index: a yearly FD.zip containing a tab-separated index.
Only FilingType 'P' rows are Periodic Transaction Reports.
The filing date in the index is the disclosure date; the PDF's
signed date is a cross-check and is never used as the public date.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime

import requests
from pypdf import PdfReader

from ..amounts import parse_bounds
from ..config import Settings
from ..models import FilingInfo, Politician, TradeInfo

OWNERS = {"SP", "JT", "DC", "CH", "PP"}
_DATE_RE = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")
_TYPE_RE = re.compile(r"^(P|S|E)(?:\s*\(.*\))?$")


@dataclass
class HouseRow:
    prefix: str
    last: str
    first: str
    filing_type: str
    state_dst: str
    year: str
    filing_date: str
    doc_id: str


def parse_index(text: str) -> list[HouseRow]:
    rows: list[HouseRow] = []
    for line in text.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) < 9:
            continue
        prefix, last, first, _suffix, ftype, dst, year, filing, doc = (
            p.strip() for p in parts[:9]
        )
        if not doc or not last:
            continue
        rows.append(
            HouseRow(
                prefix=prefix,
                last=last,
                first=first,
                filing_type=ftype,
                state_dst=dst,
                year=year,
                filing_date=filing,
                doc_id=doc,
            )
        )
    return rows


def parse_date(text: str) -> str | None:
    text = text.strip()
    if not text:
        return None
    for fmt in ("%m/%d/%Y", "%m-%d-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _lines(page_fragments: list[tuple[float, float, str]]) -> list[list[tuple[float, str]]]:
    """Bucket (x, y, text) fragments into lines, in first-appearance order."""
    buckets: dict[int, list[tuple[float, str]]] = {}
    order: list[int] = []
    for x, y, text in page_fragments:
        bucket = int(round(y / 5.0))
        if bucket not in buckets:
            buckets[bucket] = []
            order.append(bucket)
        buckets[bucket].append((x, text))
    return [sorted(buckets[b]) for b in order]


def _page_fragments(pdf_bytes: bytes) -> list[list[tuple[float, float, str]]]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    out: list[list[tuple[float, float, str]]] = []
    for page in reader.pages:
        fragments: list[tuple[float, float, str]] = []

        def visitor(text, cm, tm, font_dict, font_size, _f=fragments):
            cleaned = text.replace("\x00", "").strip()
            if cleaned:
                _f.append((float(tm[4]), float(tm[5]), cleaned))

        page.extract_text(visitor_text=visitor)
        out.append(fragments)
    return out


def parse_house_ptr(pdf_bytes: bytes) -> list[TradeInfo]:
    """Parse PTR PDFs by fragment column positions.

    Columns on the House template: owner ~57, asset ~109, transaction
    type ~320, date ~406, notification ~479, amount ~565. Sub-owner
    rows (``S O:``) sit on their own line in the asset column but
    belong to the preceding trade, so they are discarded between the
    filing-status row and the next trade row rather than being
    concatenated into its asset name. Lines are kept in visitor order,
    because y direction is not stable across PDF producers.
    """
    pages = _page_fragments(pdf_bytes)
    trades: list[TradeInfo] = []
    current: dict | None = None
    finished = False

    def flush():
        nonlocal current
        if current is None:
            return
        asset_raw = " ".join(current["asset"]).strip()
        asset_re = re.search(r"\[([A-Z]{1,4})\]", asset_raw)
        asset_type = asset_re.group(1) if asset_re else None
        asset = asset_raw
        if asset_re:
            asset = asset_raw[: asset_re.start()].strip()
        ticker = None
        ticker_match = re.search(r"\(([A-Z]{1,5})\)", asset)
        if ticker_match:
            ticker = ticker_match.group(1)
        amount_text = " ".join(current["amount"]).strip() if current["amount"] else None
        low, high = parse_bounds(amount_text) if amount_text else (None, None)
        trades.append(
            TradeInfo(
                source_trade_index=len(trades),
                asset_name=asset,
                direction=current["direction"],
                trade_date=parse_date(current["date"]),
                notification_date=parse_date(current["notif"]),
                ticker=ticker,
                asset_type=asset_type,
                owner=current.get("owner"),
                amount_text=amount_text,
                amount_low=low,
                amount_high=high,
                raw_text=" ".join(current["raw"]).strip(),
                resolve_confidence="official" if ticker else "unresolved",
            )
        )
        current = None

    for page_fragments in pages:
        for line in _lines(page_fragments):
            joined = " ".join(text for _, text in line)
            if finished:
                break
            if "* For the complete list" in joined or "I CERTIFY" in joined:
                flush()
                finished = True
                break
            if re.match(r"^F\s*S:\s*", joined):
                flush()
                continue
            type_text = ""
            date_text = ""
            notif_text = ""
            has_trade = False
            for x, text in line:
                if 315 <= x < 400 and not type_text:
                    if _TYPE_RE.match(text.strip()):
                        type_text = text.strip()
                elif 400 <= x < 470 and not date_text and _DATE_RE.search(text):
                    date_text = _DATE_RE.search(text).group(0)
                elif 470 <= x < 560 and not notif_text and _DATE_RE.search(text):
                    notif_text = _DATE_RE.search(text).group(0)
            if type_text and date_text:
                has_trade = True
            if has_trade:
                flush()
                current = {
                    "direction": {"P": "BUY", "S": "SELL", "E": "EXCHANGE"}[type_text[0]],
                    "date": date_text,
                    "notif": notif_text,
                    "owner": None,
                    "asset": [],
                    "amount": [],
                    "raw": [],
                }
                for x, text in line:
                    if x < 95 and text.strip() in OWNERS:
                        current["owner"] = text.strip()
                    elif 95 <= x < 320:
                        current["asset"].append(text)
                    elif x >= 560:
                        current["amount"].append(text)
                current["raw"].append(joined)
            elif current is not None:
                # A continuation line (asset wrap, amount wrap) before
                # the status row; ignore lines that are neither.
                for x, text in line:
                    if 95 <= x < 320:
                        current["asset"].append(text)
                    elif x >= 560:
                        current["amount"].append(text)
                if current["asset"] or current["amount"]:
                    current["raw"].append(joined)
        if finished:
            break
    flush()
    return trades


def load_house_index(year: int, session: requests.Session, settings: Settings) -> list[HouseRow]:
    url = f"{settings.house_base}/financial-pdfs/{year}FD.zip"
    resp = session.get(url, timeout=settings.http_timeout)
    resp.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
        name = f"{year}FD.txt"
        text = z.read(name).decode("utf-8", "replace")
    return parse_index(text)


def fetch_house_ptr(
    doc_id: str, year: int, session: requests.Session, settings: Settings
) -> bytes:
    url = f"{settings.house_base}/ptr-pdfs/{year}/{doc_id}.pdf"
    resp = session.get(url, timeout=settings.http_timeout)
    resp.raise_for_status()
    return resp.content


def politician_for(row: HouseRow) -> Politician:
    state = row.state_dst[:2] if row.state_dst else None
    district = row.state_dst[2:] if len(row.state_dst) > 2 else None
    full = f"{row.prefix} {row.first} {row.last}".strip()
    full = re.sub(r"\s+", " ", full)
    return Politician(
        branch="house",
        full_name=full,
        first_name=row.first,
        last_name=row.last,
        source_key=f"house:{row.last.lower()}-{row.first.lower()}-{row.state_dst}",
        state=state,
        district=district or None,
    )


def filing_for(row: HouseRow, pdf_bytes: bytes) -> FilingInfo:
    return FilingInfo(
        source="house_clerk",
        source_doc_id=row.doc_id,
        filing_type="periodic",
        filing_date=parse_date(row.filing_date),
        disclosure_date=parse_date(row.filing_date) or "",
        filing_url=(
            f"https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/"
            f"{row.year}/{row.doc_id}.pdf"
        ),
    )
