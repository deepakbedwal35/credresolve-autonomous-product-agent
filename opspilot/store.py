"""OpsPilot's persistent state: the case file, approvals, knowledge and the audit log.

Rule: append, don't overwrite. Classifications, PRD versions and decisions keep their history,
so nothing agreed is ever silently lost and every change can be audited.
See docs/04-data-model.md.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL UNIQUE,
    role    TEXT NOT NULL CHECK (role IN ('requester','pm','engineer','approver','admin'))
);

CREATE TABLE IF NOT EXISTS requests (
    id            INTEGER PRIMARY KEY,
    requester_id  INTEGER NOT NULL REFERENCES users(id),
    title         TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'gathering',
    type          TEXT,
    duplicate_of  INTEGER REFERENCES requests(id),
    assignee_id   INTEGER REFERENCES users(id),
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watchers (
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    user_id     INTEGER NOT NULL REFERENCES users(id),
    PRIMARY KEY (request_id, user_id)
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    author      TEXT NOT NULL,             -- 'agent' or a user name
    user_id     INTEGER REFERENCES users(id),
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS facts (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    key         TEXT NOT NULL,
    value       TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('known','assumed','disputed')),
    source      TEXT NOT NULL,             -- 'user:<name>', 'evidence:<id>', 'inferred'
    created_at  TEXT NOT NULL,
    superseded  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS questions (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    text        TEXT NOT NULL,
    why         TEXT NOT NULL,
    target_user INTEGER REFERENCES users(id),
    status      TEXT NOT NULL DEFAULT 'open',   -- open / answered / dropped
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS classifications (
    id            INTEGER PRIMARY KEY,
    request_id    INTEGER NOT NULL REFERENCES requests(id),
    type          TEXT NOT NULL CHECK (type IN ('bug','feature','enhancement','config','duplicate','unclear')),
    confidence    REAL NOT NULL,
    rationale     TEXT NOT NULL,
    evidence_ids  TEXT NOT NULL DEFAULT '[]',
    decided_by    TEXT NOT NULL DEFAULT 'agent',   -- 'agent' or 'human:<name>'
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    tool        TEXT NOT NULL,
    input       TEXT NOT NULL,
    output      TEXT NOT NULL,
    is_error    INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fix_attempts (
    id           INTEGER PRIMARY KEY,
    request_id   INTEGER NOT NULL REFERENCES requests(id),
    attempt_no   INTEGER NOT NULL,
    hypothesis   TEXT NOT NULL,
    branch       TEXT,
    worktree     TEXT,
    diff         TEXT,
    test_output  TEXT,
    status       TEXT NOT NULL DEFAULT 'proposed',  -- proposed / tests_passed / tests_failed / pr_opened / abandoned
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pull_requests (
    id           INTEGER PRIMARY KEY,
    request_id   INTEGER NOT NULL REFERENCES requests(id),
    attempt_id   INTEGER NOT NULL REFERENCES fix_attempts(id),
    branch       TEXT NOT NULL,
    title        TEXT NOT NULL,
    body         TEXT NOT NULL,
    url          TEXT,
    status       TEXT NOT NULL DEFAULT 'open',   -- open / merged / rejected
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prd_versions (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    version     INTEGER NOT NULL,
    content     TEXT NOT NULL,
    change_note TEXT NOT NULL,
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS decisions (
    id           INTEGER PRIMARY KEY,
    request_id   INTEGER NOT NULL REFERENCES requests(id),
    topic        TEXT NOT NULL,
    statement    TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('proposed','agreed','superseded','rejected')),
    source       TEXT NOT NULL,          -- who said it
    superseded_by INTEGER REFERENCES decisions(id),
    created_at   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conflicts (
    id             INTEGER PRIMARY KEY,
    request_id     INTEGER NOT NULL REFERENCES requests(id),
    decision_id    INTEGER NOT NULL REFERENCES decisions(id),
    new_statement  TEXT NOT NULL,
    raised_by      TEXT NOT NULL,
    analysis       TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open',   -- open / resolved
    resolution     TEXT,
    resolved_by    TEXT,
    created_at     TEXT NOT NULL,
    resolved_at    TEXT
);

CREATE TABLE IF NOT EXISTS approvals (
    id             INTEGER PRIMARY KEY,
    request_id     INTEGER NOT NULL REFERENCES requests(id),
    kind           TEXT NOT NULL CHECK (kind IN ('prd','config_change','conflict')),
    target         TEXT NOT NULL,        -- JSON describing what is being approved
    summary        TEXT NOT NULL,
    approver_role  TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',   -- pending / approved / rejected
    decided_by     TEXT,
    comment        TEXT,
    created_at     TEXT NOT NULL,
    decided_at     TEXT
);

CREATE TABLE IF NOT EXISTS tickets (
    id                   INTEGER PRIMARY KEY,
    request_id           INTEGER NOT NULL REFERENCES requests(id),
    title                TEXT NOT NULL,
    description          TEXT NOT NULL,
    acceptance_criteria  TEXT NOT NULL,      -- JSON list
    decision_ids         TEXT NOT NULL DEFAULT '[]',
    owner_team           TEXT,
    status               TEXT NOT NULL DEFAULT 'todo',  -- todo / in_progress / blocked / done
    blocked_reason       TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS followups (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    target      TEXT NOT NULL,          -- user name or role
    reason      TEXT NOT NULL,
    due_at      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',  -- pending / sent / cancelled
    sent_at     TEXT
);

CREATE TABLE IF NOT EXISTS notifications (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER REFERENCES requests(id),
    target      TEXT NOT NULL,          -- user name or role
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    read        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS knowledge_items (
    id             INTEGER PRIMARY KEY,
    kind           TEXT NOT NULL,       -- business_rule / product_doc / resolved_case / prd / feedback
    title          TEXT NOT NULL,
    body           TEXT NOT NULL,
    source         TEXT NOT NULL,
    priority       INTEGER NOT NULL DEFAULT 50,   -- higher wins on conflict (rules 100 > docs 70 > cases 50)
    valid_from     TEXT NOT NULL,
    superseded_by  INTEGER REFERENCES knowledge_items(id),
    request_id     INTEGER REFERENCES requests(id)
);

CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(title, body, content='knowledge_items', content_rowid='id');

CREATE TRIGGER IF NOT EXISTS knowledge_ai AFTER INSERT ON knowledge_items BEGIN
    INSERT INTO knowledge_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
END;

CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    target      TEXT NOT NULL,         -- classification / question / fix / prd / other
    was_correct INTEGER NOT NULL,
    correction  TEXT NOT NULL,
    given_by    TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id             INTEGER PRIMARY KEY,
    request_id     INTEGER REFERENCES requests(id),
    actor          TEXT NOT NULL,       -- 'agent', 'worker', 'policy', or 'user:<name>'
    action         TEXT NOT NULL,
    details        TEXT NOT NULL,       -- JSON
    model          TEXT,
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    cost_usd       REAL,
    latency_ms     REAL,
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id          INTEGER PRIMARY KEY,
    request_id  INTEGER NOT NULL REFERENCES requests(id),
    trigger     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'running',   -- running / done / failed
    steps       INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    started_at  TEXT NOT NULL,
    finished_at TEXT
);
"""

DEMO_USERS = [
    ("riya", "requester"),      # operations manager raising issues
    ("omar", "requester"),      # ops head (second stakeholder for conflicts)
    ("priya", "pm"),
    ("eshan", "engineer"),
    ("chitra", "approver"),     # compliance
    ("admin", "admin"),
]


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect() -> sqlite3.Connection:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(seed_users: bool = True) -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        if seed_users:
            conn.executemany("INSERT OR IGNORE INTO users (name, role) VALUES (?, ?)", DEMO_USERS)


# ---------- small helpers used everywhere ----------

def rows(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def row(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> dict | None:
    r = conn.execute(sql, params).fetchone()
    return dict(r) if r else None


def insert(conn: sqlite3.Connection, table: str, **values: Any) -> int:
    values = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in values.items()}
    cols = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values()))
    return cur.lastrowid


def update(conn: sqlite3.Connection, table: str, id_: int, **values: Any) -> None:
    values = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in values.items()}
    sets = ", ".join(f"{k} = ?" for k in values)
    conn.execute(f"UPDATE {table} SET {sets} WHERE id = ?", (*values.values(), id_))


def user_by_name(conn: sqlite3.Connection, name: str) -> dict | None:
    return row(conn, "SELECT * FROM users WHERE name = ?", (name,))


def set_request_status(conn: sqlite3.Connection, request_id: int, status: str, **extra: Any) -> None:
    update(conn, "requests", request_id, status=status, updated_at=now(), **extra)


def notify(conn: sqlite3.Connection, request_id: int | None, target: str, text: str) -> None:
    insert(conn, "notifications", request_id=request_id, target=target, text=text, created_at=now())
