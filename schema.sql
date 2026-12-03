-- Politrader schema (SQLite, deliberately portable: TEXT/INTEGER/REAL only).
-- A filling can have a different disclosure date to every trade's
-- trade_date. Simulations, not the schema, must use disclosure_date.
-- Nothing in this schema stores investment advice.
CREATE TABLE IF NOT EXISTS politicians (
  id TEXT PRIMARY KEY,
  branch TEXT NOT NULL CHECK (branch IN ('house','senate','executive')),
  full_name TEXT NOT NULL,
  first_name TEXT,
  last_name TEXT,
  party TEXT,
  state TEXT,
  district TEXT,
  agency TEXT,
  source_key TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (branch, source_key)
);
CREATE TABLE IF NOT EXISTS securities (
  ticker TEXT PRIMARY KEY,
  canonical_name TEXT,
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS filings (
  id TEXT PRIMARY KEY,
  politician_id TEXT NOT NULL REFERENCES politicians(id),
  source TEXT NOT NULL CHECK (source IN ('house_clerk','senate_efd','oge','aggregator')),
  source_doc_id TEXT NOT NULL,
  filing_type TEXT NOT NULL,
  filing_date TEXT,
  disclosure_date TEXT NOT NULL,
  filing_url TEXT,
  raw_path TEXT,
  source_hash TEXT,
  fetched_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE (source, source_doc_id)
);
-- A trade keeps its raw amount range and raw asset text even when its
-- ticker could not be resolved: the row is kept, not hidden.
CREATE TABLE IF NOT EXISTS trades (
  id TEXT PRIMARY KEY,
  filing_id TEXT NOT NULL REFERENCES filings(id),
  politician_id TEXT NOT NULL REFERENCES politicians(id),
  source_trade_index INTEGER NOT NULL,
  trade_date TEXT,
  notification_date TEXT,
  direction TEXT CHECK (direction IN ('BUY','SELL','EXCHANGE')),
  asset_name TEXT NOT NULL,
  ticker TEXT,
  asset_type TEXT,
  owner TEXT,
  amount_text TEXT,
  amount_low INTEGER,
  amount_high INTEGER,
  amount_mid REAL,
  raw_text TEXT,
  resolve_confidence TEXT CHECK (resolve_confidence IN ('official','resolved','unresolved')) NOT NULL DEFAULT 'unresolved',
  UNIQUE (filing_id, source_trade_index)
);
CREATE INDEX IF NOT EXISTS trades_politician_date ON trades(politician_id, trade_date);
CREATE INDEX IF NOT EXISTS trades_ticker ON trades(ticker);
CREATE TABLE IF NOT EXISTS prices (
  ticker TEXT NOT NULL,
  date TEXT NOT NULL,
  open REAL, high REAL, low REAL, close REAL, adj_close REAL,
  volume INTEGER,
  source TEXT NOT NULL DEFAULT 'yahoo',
  PRIMARY KEY (ticker, date)
);
CREATE TABLE IF NOT EXISTS document_requests (
  id TEXT PRIMARY KEY,
  request_key TEXT NOT NULL UNIQUE,
  politician_id TEXT REFERENCES politicians(id),
  source TEXT NOT NULL DEFAULT 'oge',
  official_name TEXT NOT NULL,
  agency TEXT,
  title TEXT,
  document_type TEXT NOT NULL,
  doc_date TEXT,
  request_form_url TEXT,
  status TEXT NOT NULL DEFAULT 'discovered'
    CHECK (status IN ('discovered','requested','submitted','received','imported','denied','duplicate')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS document_requests_status ON document_requests(status);
CREATE TABLE IF NOT EXISTS simulation_runs (
  id TEXT PRIMARY KEY,
  run_label TEXT NOT NULL,
  entry_rule TEXT NOT NULL DEFAULT 'next_trading_day_close',
  horizons TEXT NOT NULL DEFAULT '30,90,180',
  weighting TEXT NOT NULL DEFAULT 'equal',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- A simulated signal is a deduplicated trade (one politician, ticker,
-- trade date and direction, possibly filed in several filings). The
-- entry is set from the earliest public disclosure of the group, and a
-- representative trade is stored for audit.
CREATE TABLE IF NOT EXISTS trade_simulations (
  id TEXT PRIMARY KEY,
  simulation_run_id TEXT NOT NULL REFERENCES simulation_runs(id),
  trade_id TEXT REFERENCES trades(id),
  signal_key TEXT NOT NULL,
  politician_id TEXT NOT NULL REFERENCES politicians(id),
  ticker TEXT NOT NULL,
  entry_date TEXT,
  exit_date TEXT,
  horizon_days INTEGER NOT NULL,
  entry_price REAL,
  exit_price REAL,
  trade_return REAL,
  benchmark_return REAL,
  excess_return REAL,
  UNIQUE (simulation_run_id, signal_key, horizon_days)
);
CREATE TABLE IF NOT EXISTS politician_simulations (
  id TEXT PRIMARY KEY,
  simulation_run_id TEXT NOT NULL REFERENCES simulation_runs(id),
  politician_id TEXT NOT NULL REFERENCES politicians(id),
  horizon_days INTEGER NOT NULL,
  trades_count INTEGER NOT NULL,
  mean_return REAL,
  benchmark_mean_return REAL,
  excess_mean_return REAL,
  win_rate REAL,
  UNIQUE (simulation_run_id, politician_id, horizon_days)
);
CREATE TABLE IF NOT EXISTS ingest_runs (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,
  started_at TEXT NOT NULL DEFAULT (datetime('now')),
  ended_at TEXT,
  parameters TEXT,
  filings_seen INTEGER NOT NULL DEFAULT 0,
  filings_new INTEGER NOT NULL DEFAULT 0,
  trades_seen INTEGER NOT NULL DEFAULT 0,
  trades_new INTEGER NOT NULL DEFAULT 0,
  errors INTEGER NOT NULL DEFAULT 0,
  notes TEXT
);
