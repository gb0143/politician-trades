"""OGE executive-branch 278-T filings.

The API is a DataTables endpoint: ``search[value]`` filters, ``start``
and ``length`` paginate. The ``type`` field embeds one link. A direct
PDF link whose link text is ``278 Transaction`` is a downloadable
transaction report. Anything whose link says ``Request this Document``
is not downloadable and is recorded as a document-request coverage gap,
not invented; non-transaction forms (Annual, Nominee, Termination,
Ethics Agreement) are not trades. Rows marked ``(Amended ...)`` are
skipped, their layout is a line-item amendment, not a fresh filing.

278-T PDFs are OCR of scanned images. The parser tolerates missing
slashes and commas, but parsers must not report what is not readable:
rows without a usable direction/date are not returned.
"""
from __future__ import annotations

import hashlib
import io
import re
from datetime import date

import requests
from pypdf import PdfReader

from ..amounts import parse_bounds
from ..config import Settings
from ..models import Politician, TradeInfo

_API = "/API.xsp/v3/rest"


def _extract_links(html: str) -> list[tuple[str, str]]:
    return [
        (href, text)
        for href, text in re.findall(r"<a\s+href='([^']+)'[^>]*>(.*?)</a>", html, re.S)
    ]


def _iso_date(value: str | None) -> str | None:
    if not value:
        return None
    return value[:10].strip() or None


def _parse_name(raw: str) -> str:
    return " ".join(raw.split())


def _split_name(full: str) -> tuple[str | None, str | None]:
    # "Trump, Donald J" -> ("Donald J", "Trump")
    head, sep, tail = full.partition(",")
    if sep:
        return tail.strip() or None, head.strip()
    parts = full.split()
    return (parts[0] if parts else None), (parts[-1] if len(parts) > 1 else None)


def list_oge_rows(
    session: requests.Session,
    settings: Settings,
    *,
    search: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    rows: list[dict] = []
    start = 0
    page_size = 100
    while True:
        resp = session.get(
            f"{settings.oge_base}{_API}",
            params={
                "draw": 1,
                "start": start,
                "length": page_size,
                "search[value]": search or "",
            },
            timeout=settings.http_timeout,
        )
        resp.raise_for_status()
        body = resp.json()
        data = body.get("data") or []
        total = int(body.get("recordsFiltered", len(data)))
        for item in data:
            name = _parse_name(item.get("name", ""))
            if search and search.lower() not in name.lower():
                continue
            rows.append(item)
            if limit is not None and len(rows) >= limit:
                return rows
        if start + page_size >= total or not data:
            break
        start += page_size
    return rows


def classify_row(item: dict) -> str:
    """Values: direct, request, other."""
    links = _extract_links(item.get("type", ""))
    if not links:
        return "other"
    href, text = links[0]
    if "Request this Document" in text:
        return "request"
    if href.endswith(".pdf") and text.strip().startswith("278 Transaction"):
        if "(Amended" in item.get("type", ""):
            return "other"
        return "direct"
    return "other"


def direct_pdf_url(item: dict) -> str | None:
    links = _extract_links(item.get("type", ""))
    return links[0][0] if links else None


def direct_filing_key(item: dict) -> str:
    url = direct_pdf_url(item) or ""
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def request_key(item: dict) -> str:
    parts = "|".join(
        [
            item.get("name", ""),
            item.get("agency", ""),
            item.get("title", ""),
            item.get("type", "").strip()[:20],
            item.get("docDate", "")[:10],
        ]
    )
    return hashlib.sha256(parts.encode()).hexdigest()[:16]


def politician_for(item: dict) -> Politician:
    first, last = _split_name(item.get("name", ""))
    full = item.get("name", "")
    return Politician(
        branch="executive",
        full_name=full,
        first_name=first,
        last_name=last,
        source_key=f"oge:{full.lower().replace(' ', '-')}",
        agency=item.get("agency") or None,
    )


def _candidate_dates(text: str):
    """Yield validated ISO dates from OCR-tolerant patterns, in order."""
    # OCR letters inside a slash date, e.g. 2/2Bl2025 for 2/28/2025.
    def _fix_token(match):
        mapping = {"B": "8", "l": "1", "O": "0", "o": "0", "S": "5", "s": "5", "Z": "2", "Q": "9", "T": "7", "I": "1"}
        return "".join(mapping.get(c, c) for c in match.group(0))

    text = re.sub(r"\d{1,2}/[0-9A-Za-z/]+", _fix_token, text)
    # OCR letters in years, e.g. 202S for 2025 or 2025 rendered as 202S.
    def _fix_year(match):
        year = match.group(3)
        mapping = {"S": "5", "s": "5", "O": "0", "o": "0", "I": "1", "l": "1", "B": "8", "Z": "2", "Q": "9", "T": "7", "A": "4"}
        fixed = "".join(mapping.get(c, c) for c in year)
        return f"{match.group(1)}/{match.group(2)}/{fixed}"

    text = re.sub(r"(\d{1,2})/(\d{1,2})/([0-9A-Za-z]{4})", _fix_year, text)
    for m in re.finditer(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", text):
        month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if year < 100:
            year += 2000
        try:
            if 2000 <= year <= 2035:
                yield date(year, month, day).isoformat()
        except ValueError:
            continue
    # OCR artifact: the slash between day and year is dropped and a stray
    # digit appears, e.g. 1/2812025, 6/512025, 6/1212025. The day is all
    # digits except the last five, the year is the last four.
    for m in re.finditer(r"(\d{1,2})/(\d{5,7})(?!\d)", text):
        rest = m.group(2)
        try:
            month = int(m.group(1))
            day = int(rest[:-5])
            year = int(rest[-4:])
            if 2000 <= year <= 2035:
                yield date(year, month, day).isoformat()
        except ValueError:
            continue
    for m in re.finditer(r"(\d{1,2})-(\d{1,2})-(\d{4})", text):
        month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            if 2000 <= year <= 2035:
                yield date(year, month, day).isoformat()
        except ValueError:
            continue
    # Slash rendered as '1': a digit-only token where removing one or
    # two '1's (the OCR slash) leaves a valid MM/DD/YYYY or M/DD/YYYY.
    # e.g. 312412025 -> 3242025 (3/24/2025), 51512025 -> 5152025 (5/15/2025).
    import itertools

    for token_match in re.finditer(r"\d{7,10}", text):
        token = token_match.group(0)
        if any(c not in "0123456789" for c in token):
            continue
        for remove_count in (1, 2):
            for remove_positions in itertools.combinations(
                range(1, len(token) - 1), remove_count
            ):
                if any(token[pos] != "1" for pos in remove_positions):
                    continue
                remaining = "".join(
                    c for idx, c in enumerate(token) if idx not in remove_positions
                )
                if len(remaining) == 7:
                    month, day, year = int(remaining[0]), int(remaining[1:3]), int(remaining[3:])
                    try:
                        if 2000 <= year <= 2035:
                            yield date(year, month, day).isoformat()
                    except ValueError:
                        continue
                elif len(remaining) == 8:
                    month, day, year = int(remaining[:2]), int(remaining[2:4]), int(remaining[4:])
                    try:
                        if 2000 <= year <= 2035:
                            yield date(year, month, day).isoformat()
                    except ValueError:
                        continue
    # Missing first slash with a stray '1' inserted after the month,
    # e.g. 2121/2025 for 2/21/2025 and 2124/2025 for 2/24/2025; and the
    # plain slash-drop e.g. 221/2025 for 2/21/2025 (3 digits).
    for m in re.finditer(r"(\d{3,4})/(\d{4})", text):
        before, year = m.group(1), int(m.group(2))
        candidates: list[tuple[int, int]] = []
        if len(before) == 3:
            candidates.append((int(before[0]), int(before[1:])))
        if len(before) == 4:
            # Stray '1' is more likely than a two-digit month of 21.
            candidates.append((int(before[0]), int(before[2:])))
            candidates.append((int(before[:2]), int(before[2:])))
        for month, day in candidates:
            try:
                if 2000 <= year <= 2035:
                    yield date(year, month, day).isoformat()
            except ValueError:
                continue


def _parse_date(text: str) -> str | None:
    for candidate in _candidate_dates(text):
        return candidate
    return None


def _normalize_amount_amount(text: str) -> str:
    # OCR inserts spaces around commas and dollars: '$1 ,000,000'.
    text = re.sub(r"\s*([,$])\s*", r"\1", text)
    text = text.replace("\u2022", "-").replace("\u00b7", "-").replace("\u2013", "-").replace("\u2014", "-")
    return text


def _parse_amount_piece(part: str) -> int | None:
    """OCR-tolerant integer for a single amount endpoint."""
    piece = part.strip()
    if not piece:
        return None
    # A leading $ is occasionally OCRed as S/s (and may also appear
    # after a dropped glyph). Drop one leading S/s that stands for $.
    if piece.startswith("$"):
        piece = piece[1:]
    elif piece.startswith(("S", "s")):
        # 'S' or 's' standing for '$' at the start of an amount.
        piece = piece[1:]
    digit_like = {"S": "5", "s": "5", "O": "0", "o": "0", "I": "1", "l": "1", "B": "8", "g": "9", "Q": "9", "T": "7"}
    digits = []
    for char in piece:
        if char.isdigit():
            digits.append(char)
        elif char in digit_like:
            digits.append(digit_like[char])
        elif char in ".,":
            continue
        elif char.isspace():
            continue
        else:
            return None
    if not digits or len(digits) < 4 or len(digits) > 8:
        return None
    value = int("".join(digits))
    return value if value > 0 else None


def _amount_lo_hi(text: str) -> tuple[str | None, int | None, int | None]:
    cleaned = _normalize_amount_amount(text)
    match = re.search(r"([S$s$\d][\d.,SsoOIlB]*)\s*-\s*([S$s$\d][\d.,SsoOIlB]*)", cleaned)
    if not match:
        return None, None, None
    low = _parse_amount_piece(match.group(1))
    high = _parse_amount_piece(match.group(2))
    if low is None or high is None or high <= low or high > 10**10:
        return None, None, None
    return f"${low:,} - ${high:,}", low, high


_ROW_MARKER_RE = re.compile(r"(?<!\d)(?:\d{1,3}[A-Za-z]?)\s+(?:[-.]\s*)?(?:YES|NO)\b")


def _split_row_markers(raw_line: str) -> list[str]:
    """Split a physical line at embedded row markers.

    Some pages concatenate two rows into one extracted line, e.g.
    ``... $500,000 185 YES`` at the end of a line. Splitting at each
    marker preserves the row boundaries that a line-based scan would
    collapse into one chunk. A trailing bare row number is also split
    off: its flag lives on later lines.
    """
    stripped = raw_line.strip()
    # Find all marker positions (search repeatedly from each match end).
    markers: list[int] = []
    pos = 0
    while True:
        match = _ROW_MARKER_RE.search(stripped, pos)
        if not match:
            break
        markers.append(match.start())
        pos = match.end()
    if not markers:
        out = [stripped] if stripped else []
    else:
        bounds = [0] + markers + [len(stripped)]
        out = []
        for start, end in zip(bounds, bounds[1:]):
            piece = stripped[start:end].strip()
            if piece:
                out.append(piece)
    # Split trailing bare numbers from a piece that ends with one.
    segments: list[str] = []
    for piece in out:
        match = re.search(r"(.*\S)\s+(\d{1,3}[A-Za-z]?)$", piece)
        if match and match.group(1) and len(match.group(1)) > 3:
            segments.append(match.group(1).strip())
            segments.append(match.group(2).strip())
        else:
            segments.append(piece)
    return [s for s in segments if s]


def _direction_match(text: str):
    """Locate the transaction direction word in row text with fuzzy OCR.

    Asset names contain tokens like PUBLIC, so this is not a substring
    search: it scans word tokens (OCR punctuation removed) and treats
    as BUY a token that starts with 'purch' or with 'pun' and ends
    'hase' (e.g. Pun:hase).
    """
    for token_match in re.finditer(r"\S+", text):
        cleaned = re.sub(r"[^A-Za-z]", "", token_match.group(0)).lower()
        if not cleaned:
            continue
        if re.match(r"^purchas\w*$", cleaned):
            return "BUY", token_match.start(), token_match.end()
        if cleaned.startswith("pun") and cleaned.endswith("hase"):
            return "BUY", token_match.start(), token_match.end()
        if cleaned in ("sale", "sell", "sal"):
            return "SELL", token_match.start(), token_match.end()
        if cleaned == "exchange":
            return "EXCHANGE", token_match.start(), token_match.end()
    return None, 0, 0


def _is_row_start(line: str) -> bool:
    m = re.match(r"^\s*(\d+[A-Za-z]*)\s+(.{0,14})", line)
    if not m:
        return False
    return bool(re.search(r"\b(YES|NO)\b", m.group(2)))


def parse_oge_278t(pdf_bytes: bytes) -> list[TradeInfo]:
    reader = PdfReader(io.BytesIO(pdf_bytes))
    trades: list[TradeInfo] = []
    total_index = 0
    for page in reader.pages:
        raw_lines = (page.extract_text() or "").splitlines()
        lines: list[str] = []
        for raw_line in raw_lines:
            lines.extend(_split_row_markers(raw_line))
        # Merge a row-number flag that OCR split across lines, e.g.
        # '507', 'I', 'YES' on separate lines.
        merged: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if (
                re.fullmatch(r"\d+", line)
                and i + 2 < len(lines)
                and lines[i + 1].strip() == "I"
                and lines[i + 2].strip() == "YES"
            ):
                merged.append(f"{line} YES")
                i += 3
                continue
            if (
                re.match(r"\d+\s+I$", line)
                and i + 1 < len(lines)
                and lines[i + 1].strip() == "YES"
            ):
                merged.append(f"{line.split()[0]} YES")
                i += 2
                continue
            if re.fullmatch(r"\d+", line):
                # Bare number whose flag is on a later line, e.g. '311'
                # then the description, then 'YES' on its own line.
                yes_idx = None
                for offset in range(1, 5):
                    if i + offset < len(lines) and lines[i + offset].strip() in ("YES", "NO"):
                        yes_idx = i + offset
                        break
                if yes_idx is not None:
                    merged.append(f"{line} {lines[yes_idx].strip()}")
                    for between in range(i + 1, yes_idx):
                        merged.append(lines[between].strip())
                    i = yes_idx + 1
                    continue
            merged.append(line)
            i += 1
        # Amounts sit in their own column on some pages: a standalone
        # 'Amount' line followed by one amount per row in order.
        amount_start = -1
        page_amounts: list[str | None] = []
        for idx, line in enumerate(merged):
            if line.strip() == "Amount" and idx + 1 < len(merged):
                candidate = _amount_lo_hi(merged[idx + 1])
                if candidate[0]:
                    amount_start = idx
                    j = idx + 1
                    # Positional: one entry per line, even when a line
                    # does not parse (e.g. 'f' for a garbled amount).
                    while j < len(merged):
                        parsed = _amount_lo_hi(merged[j])
                        page_amounts.append(parsed[0] if parsed else None)
                        j += 1
                    break
        row_lines = merged[:amount_start] if amount_start >= 0 else merged
        chunks: list[list[str]] = []
        current: list[str] | None = None
        for line in row_lines:
            stripped = line.strip()
            if _is_row_start(stripped):
                if current is not None:
                    chunks.append(current)
                current = [stripped]
            elif current is not None and stripped:
                current.append(stripped)
        if current is not None:
            chunks.append(current)
        page_trades: list[TradeInfo] = []
        for chunk in chunks:
            text = " ".join(chunk)
            direction, dir_start, dir_end = _direction_match(text)
            if direction is None:
                continue
            suffix = text[dir_end:]
            trade_date = _parse_date(suffix)
            if not trade_date:
                continue
            amount_text, low, high = _amount_lo_hi(text)
            description = text[:dir_start]
            description = re.sub(r"^\s*\d+[A-Za-z]*\s+(?:.{0,14}?\b(?:YES|NO)\b)\s*", "", description)
            description = " ".join(description.split()).strip()
            if not description:
                continue
            low2, high2 = parse_bounds(amount_text) if amount_text else (low, high)
            page_trades.append(
                TradeInfo(
                    source_trade_index=total_index + len(page_trades),
                    asset_name=description,
                    direction=direction,
                    trade_date=trade_date,
                    amount_text=amount_text,
                    amount_low=low2 or low,
                    amount_high=high2 or high,
                    raw_text=" ".join(chunk),
                    resolve_confidence="unresolved",
                )
            )
        if page_amounts:
            for trade, amount_text in zip(page_trades, page_amounts):
                if trade.amount_text is None and amount_text:
                    low, high = parse_bounds(amount_text)
                    trade.amount_text = amount_text
                    trade.amount_low = low
                    trade.amount_high = high
        trades.extend(page_trades)
        total_index += len(page_trades)
    # Renumber globally in document order.
    for idx, trade in enumerate(trades):
        trade.source_trade_index = idx
    return trades
