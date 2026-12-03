from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Politician:
    branch: str
    full_name: str
    first_name: str | None
    last_name: str | None
    source_key: str
    party: str | None = None
    state: str | None = None
    district: str | None = None
    agency: str | None = None


@dataclass
class FilingInfo:
    source: str
    source_doc_id: str
    filing_type: str
    filing_date: str | None
    disclosure_date: str
    filing_url: str | None = None
    raw_path: str | None = None
    source_hash: str | None = None


@dataclass
class TradeInfo:
    source_trade_index: int
    asset_name: str
    direction: str | None
    trade_date: str | None = None
    notification_date: str | None = None
    ticker: str | None = None
    asset_type: str | None = None
    owner: str | None = None
    amount_text: str | None = None
    amount_low: int | None = None
    amount_high: int | None = None
    raw_text: str | None = None
    resolve_confidence: str = "unresolved"
