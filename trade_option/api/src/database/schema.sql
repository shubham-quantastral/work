CREATE TABLE IF NOT EXISTS trades (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  instrument TEXT NOT NULL,
  exchange TEXT NOT NULL,
  tradingsymbol TEXT NOT NULL,
  symboltoken TEXT NOT NULL,
  option_type TEXT NOT NULL CHECK(option_type IN ('CE','PE')),
  strike_price REAL NOT NULL,
  expiry TEXT NOT NULL,
  lots INTEGER NOT NULL,
  lot_size INTEGER NOT NULL,
  quantity INTEGER NOT NULL,
  target_points REAL NOT NULL,
  stop_loss_points REAL NOT NULL,
  target_price REAL NOT NULL,
  stop_loss_price REAL NOT NULL,
  entry_price REAL NOT NULL,
  exit_price REAL,
  ltp REAL,
  status TEXT NOT NULL CHECK(status IN ('OPEN','CLOSED')) DEFAULT 'OPEN',
  pnl REAL,
  pnl_percent REAL,
  entry_time TEXT NOT NULL,
  exit_time TEXT,
  exit_reason TEXT CHECK(exit_reason IN ('MANUAL','TARGET_HIT','STOP_LOSS_HIT')),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);

CREATE TABLE IF NOT EXISTS instrument_cache (
  token TEXT PRIMARY KEY,
  exch_seg TEXT NOT NULL,
  symbol TEXT NOT NULL,
  name TEXT NOT NULL,
  expiry TEXT,                 -- Angel One's native format, e.g. '28AUG2025' (used verbatim in tradingsymbol)
  expiry_date TEXT,            -- same expiry normalized to ISO 'YYYY-MM-DD', for date comparisons/sorting
  strike REAL,
  lotsize INTEGER,
  instrumenttype TEXT,
  tick_size REAL,
  synced_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_instr_lookup ON instrument_cache(name, instrumenttype, expiry, strike);
CREATE INDEX IF NOT EXISTS idx_instr_expiry_date ON instrument_cache(name, instrumenttype, expiry_date);

CREATE TABLE IF NOT EXISTS instrument_config (
  instrument TEXT PRIMARY KEY,
  exchange TEXT NOT NULL,
  strike_step REAL NOT NULL,
  is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS broker_sessions (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  jwt_token TEXT NOT NULL,
  refresh_token TEXT NOT NULL,
  feed_token TEXT NOT NULL,
  client_code TEXT NOT NULL,
  generated_at TEXT NOT NULL,
  expires_at TEXT
);
