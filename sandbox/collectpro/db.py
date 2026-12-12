"""SQLite access for CollectPro.

All timestamps are stored as UTC ISO-8601 strings in the form YYYY-MM-DDTHH:MM:SSZ.
All money is stored as integer paise (1 rupee = 100 paise).
"""
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / "data" / "collectpro.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    region  TEXT NOT NULL,
    team    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
    id                 INTEGER PRIMARY KEY,
    name               TEXT NOT NULL,
    phone              TEXT NOT NULL,
    region             TEXT NOT NULL,
    loan_account       TEXT NOT NULL UNIQUE,
    overdue_paise      INTEGER NOT NULL DEFAULT 0,
    whatsapp_opt_in    INTEGER NOT NULL DEFAULT 1,
    assigned_agent_id  INTEGER REFERENCES agents(id)
);

CREATE TABLE IF NOT EXISTS payments (
    id            INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers(id),
    agent_id      INTEGER REFERENCES agents(id),
    amount_paise  INTEGER NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('SUCCESS', 'FAILED', 'REFUNDED')),
    channel       TEXT NOT NULL,
    paid_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_attempts (
    id              INTEGER PRIMARY KEY,
    agent_id        INTEGER NOT NULL REFERENCES agents(id),
    customer_id     INTEGER NOT NULL REFERENCES customers(id),
    attempted_at    TEXT NOT NULL,
    outcome         TEXT NOT NULL,
    blocked_reason  TEXT
);

CREATE TABLE IF NOT EXISTS callback_consents (
    customer_id       INTEGER PRIMARY KEY REFERENCES customers(id),
    consented_at      TEXT NOT NULL,
    preferred_window  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
    id           INTEGER PRIMARY KEY,
    customer_id  INTEGER NOT NULL REFERENCES customers(id),
    channel      TEXT NOT NULL,
    template     TEXT NOT NULL,
    status       TEXT NOT NULL,
    error        TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_config (
    key          TEXT PRIMARY KEY,
    value        TEXT NOT NULL,
    description  TEXT,
    updated_by   TEXT,
    updated_at   TEXT
);
"""


def db_path() -> Path:
    return Path(os.environ.get("COLLECTPRO_DB", DEFAULT_DB))


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def get_config(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default
