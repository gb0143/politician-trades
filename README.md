# Politrader (rebuilt)

Track politician trades from official disclosures, separating the two
dates that matter: **when the trade happened** (`trade_date`) and
**when it became public** (`disclosure_date`). This is a disclosure-
tracking tool, not investment advice. Trades copied from an official
filing are not recommendations.

## Scope of this build (phase 1)

A clean, queryable database of trades and filings, for Congress plus
the executive branch. Simulation and user-facing recommendations are
later phases; nothing here scores or recommends a politician yet.

| Source | Coverage | How it is fetched |
| --- | --- | --- |
| House Clerk | House members, Periodic Transaction Reports (`FilingType='P'`) | Yearly FD zip index at `disclosures-clerk.house.gov/public_disc/financial-pdfs/{YEAR}FD.zip`, PTR PDFs at `ptr-pdfs/{YEAR}/{DocID}.pdf` |
| Senate eFD | Senators, PTR and annual transaction tables | Agreement flow to `efdsearch.senate.gov/search/home/`, then `POST /search/report/data/`, detail pages at `/search/view/ptr/{uuid}/` and `/search/view/annual/{uuid}/` |
| OGE | President, Vice President and senior executive officials | REST API at `extapps2.oge.gov/201/Presiden.nsf/API.xsp/v3/rest`, direct 278-T PDF links |

## Data model

See [schema.sql](/home/gbhatt/politician-trades/schema.sql).

- `politicians` — one row per person per branch, keyed by `(branch, source_key)`.
- `filings` — one row per disclosure, keyed by `(source, source_doc_id)`,
  with `disclosure_date` distinct from the trades inside it.
- `trades` — one row per trade, keeping the raw amount range, raw asset
  text, raw text and ticker confidence. A trade whose ticker cannot be
  resolved is kept, not hidden, and not simulated.
- `prices` — daily adjusted prices (future phase only; schema present).
- `document_requests` — OGE rows whose only link is “Request this
  Document”: they are recorded as a coverage gap, not invented.
- `ingest_runs` — one row per source run, with counts and error count.

## Disclosure date vs trade date

- House: the index `FilingDate` is the disclosure date. The PDF’s
  signed date is never used as the public date. PTRs carry both a
  transaction date and a notification date; the notification date is
  when the filer learned of the trade, not the public date.
- Senate: the filed date from the search list is the disclosure date.
  PTR and annual tables only carry transaction dates.
- OGE: `docDate` from the API is used for both `filing_date` and
  `disclosure_date` — it is the date OGE published the document. For a
  278-T, the transaction date is inside the PDF rows.
- Later simulations **must** use `filings.disclosure_date`, never
  `trades.trade_date` or `trades.notification_date`.

## Setup

```bash
uv venv .venv
uv pip install -e ".[dev]"
.venv/bin/politrader init-db
```

The project uses SQLite in `data/politrader.db` by default
(`POLITRADER_DB` overrides it). Raw PDFs/filings are saved under
`raw/` (`POLITRADER_RAW_DIR` overrides it).

## Use

```bash
.venv/bin/politrader status
.venv/bin/politrader ingest-house --year 2025 --limit 20
.venv/bin/politrader ingest-house --year 2025 --last-name Aderholt
.venv/bin/politrader ingest-senate --last-name Paul
.venv/bin/politrader ingest-oge --name Trump --limit 5
.venv/bin/politrader list-trades --limit 20
```

## Known gaps

- House PTRs that are scanned images parse as zero trades; they are
  logged as zero-trade filings, not dropped from `filings`.
- OGE 278-T PDFs are OCR of scanned images. The parser is tolerant
  (missing slashes and mixed thousand separators) but incomplete: rows
  without a usable direction and date are not returned, and amended
  278-T filings are skipped in trade ingestion. On the checked Trump
  278-T filed 2025-08-19, 505 of the 507 numbered rows parse.
  Some 2025-11 onward 278-T PDFs are image-only without an OCR text
  layer and parse as zero trades; they are kept as filings so the gap
  is visible, not silently skipped.
- Senate rows with missing or paper-scanned reports are skipped as a
  documented gap.
- OGE rows whose document is only available on request (the majority
  outside the direct-PDF set for the President and named cabinet
  officials) are stored in `document_requests`, not synthesized from
  any aggregator.

## Testing

```bash
.venv/bin/python -m pytest tests/ -v
```
