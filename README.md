# Politrader (rebuilt)

Track politician trades from official disclosures, separating the two
dates that matter: **when the trade happened** (`trade_date`) and
**when it became public** (`disclosure_date`). This is a disclosure-
tracking tool, not investment advice. Trades copied from an official
filing are not recommendations.

## Scope of this build

A clean, queryable database of trades and filings, for Congress plus
the executive branch, plus a simulation of copying each trade from the
public date. A politician's score is mean excess return over the
benchmark, not a recommendation to trade — this is still a disclosure-
tracking tool, not investment advice.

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

### Web app

```bash
.venv/bin/politrader serve
```

Open http://127.0.0.1:8000. Pages:

| Route | Shows |
| --- | --- |
| `/` | Stats, top 90-day rankings, active/upcoming signals, recent trades |
| `/rankings?horizon=90&min_trades=5` | Politicians by excess return for that horizon |
| `/signals` | One deduplicated trade signal per row, filterable by status, direction, ticker and politician, with trade date, disclosure date, entry date and simulated returns |
| `/politicians/{id}` | That politician's horizon returns, filings, recent trades |
| `/filings`, `/filings/{id}` | Filings with disclosure dates and their trades |

JSON endpoints: `/api/health`, `/api/rankings`, `/api/signals`, `/api/trades`.

The app runs a read-only FastAPI service over `data/politrader.db`. In production the same app is deployed on Vercel (see `vercel.json` and `api/index.py`); a `Dockerfile` for container hosting is also provided.

## Deployment

Live site: **https://gb0143.github.io/politician-trades/**

- GitHub Pages: a static export under `docs/` (generated with
  `.venv/bin/politrader export`) is mirrored to the `gh-pages` branch,
  which GitHub Pages serves. Data is refreshed by rebuilding the
  database, re-exporting, and pushing both branches. The static site
  keeps the same pages (home, rankings, signals, filings, politicians)
  with client-side filtering, plus the JSON copies of rankings/signals.
- Dynamic hosting: Vercel routes all requests to the FastAPI app at
  `api/index.py` (`vercel.json`), or build and run the Docker image.
  The database file included in such a deployment is a snapshot of the
  locally built DB.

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
.venv/bin/politrader prices
.venv/bin/politrader simulate
.venv/bin/politrader rank --horizon 90 --min-trades 5
```

## Simulation rule

The rule is intentionally late and simple:

- Entry: adjusted close of the first trading day **after** the
  disclosure date. A filing during a trading day cannot be traded at
  that close without lookahead.
- Exit: adjusted close N trading days after entry, N in 30, 90 or 180.
- Prices: Yahoo Finance adjusted close for the ticker and for the
  benchmark `SPY`. Prices start at the earliest filing's disclosure
  date and run to today by default (`--start`/`--end` override).
- Direction: a purchase is a long position, a sale is a short position.
- Deduplication: one signal per `(politician, ticker, trade_date,
  direction)` across filings, disclosed at the earliest filing date in
  the group. Annual reports repeat PTR trades, so without dedupe they
  would count twice.
- Weighting: equal weight per signal. A politician's score is the mean
  trade return over the horizon, and the mean SPY return over the same
  entry/exit windows for those signals. Excess = mean − benchmark mean.
- Excluded from simulation: trades with no ticker, `EXCHANGE` trades,
  and cash-like assets (money-market funds, cash-reserve funds, etc).
  Those trades stay in `trades`; they simply get no simulation rows.
- The sample ranking is small and specific to its entry periods; it
  is a tracking tool, not a follow-list. User-facing recommendations
  are a later phase.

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
