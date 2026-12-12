"""Read-only investigation tools against the sandbox application (CollectPro).

Each is safe by construction, not by instruction:
- logs and files are read, never written; paths cannot leave the sandbox
- the database is opened with SQLite's read-only mode and only single SELECT statements run
- the API tool only issues GET requests
See docs/06-tools-and-safety.md.
"""
import json
import re
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path

from ..config import settings

MAX_ROWS = 200
MAX_LINES = 60
BLOCKED_PARTS = {".venv", "data", "logs", "__pycache__", ".pytest_cache", ".git"}
SECRET_NAMES = re.compile(r"(\.env|secret|credential|\.pem|\.key)$", re.I)


class ToolError(Exception):
    pass


# ---------- logs ----------

def read_logs(contains: str | None = None, level: str | None = None, logger: str | None = None,
              since: str | None = None, until: str | None = None, limit: int = 30) -> dict:
    """Filter the JSON-lines application log. Returns counts plus the latest matching lines."""
    path = settings.sandbox_log
    if not path.exists():
        raise ToolError(f"log file not found: {path.name}")
    matches = []
    for line in path.read_text().splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if level and rec.get("level", "").upper() != level.upper():
            continue
        if logger and logger not in rec.get("logger", ""):
            continue
        if since and rec.get("ts", "") < since:
            continue
        if until and rec.get("ts", "") >= until:
            continue
        if contains and contains.lower() not in line.lower():
            continue
        matches.append(rec)
    limit = max(1, min(int(limit), MAX_LINES))
    by_msg = Counter(f'{m.get("level")} {m.get("logger")}: {m.get("msg")}' for m in matches)
    by_day = Counter(m.get("ts", "")[:10] for m in matches)
    return {
        "total_matches": len(matches),
        "counts_by_message": dict(by_msg.most_common(10)),
        "counts_by_utc_day": dict(sorted(by_day.items())[-14:]),
        "first_ts": matches[0]["ts"] if matches else None,
        "last_ts": matches[-1]["ts"] if matches else None,
        "latest": matches[-limit:],
    }


# ---------- database ----------

_SELECT_ONLY = re.compile(r"^\s*(select|with)\b", re.I)
_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|replace|attach|detach|pragma|vacuum)\b", re.I)


def check_sql(sql: str) -> None:
    stripped = sql.strip().rstrip(";")
    if ";" in stripped:
        raise ToolError("only a single statement is allowed")
    if not _SELECT_ONLY.match(stripped):
        raise ToolError("only SELECT queries are allowed")
    if _FORBIDDEN.search(stripped):
        raise ToolError("query contains a write or schema keyword; only reads are allowed")


def query_db(sql: str) -> dict:
    """Run one SELECT on the sandbox database through a read-only connection."""
    check_sql(sql)
    uri = f"file:{settings.sandbox_db}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    deadline = time.monotonic() + 10
    conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
    try:
        cur = conn.execute(sql.strip().rstrip(";"))
        fetched = cur.fetchmany(MAX_ROWS + 1)
    except sqlite3.Error as exc:
        raise ToolError(f"SQL error: {exc}") from exc
    finally:
        conn.close()
    truncated = len(fetched) > MAX_ROWS
    return {"rows": [dict(r) for r in fetched[:MAX_ROWS]], "row_count": min(len(fetched), MAX_ROWS),
            "truncated": truncated}


def db_schema() -> str:
    uri = f"file:{settings.sandbox_db}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    try:
        return "\n".join(r[0] for r in conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND sql IS NOT NULL ORDER BY name"))
    finally:
        conn.close()


# ---------- API ----------

_client = None


def _api_client():
    global _client
    if _client is None:
        import os
        from fastapi.testclient import TestClient
        os.environ["COLLECTPRO_DB"] = str(settings.sandbox_db)
        os.environ["COLLECTPRO_LOG"] = str(settings.sandbox_log)
        sys.path.insert(0, str(settings.sandbox_dir))
        from collectpro.main import app  # noqa: E402  (the sandbox app, served in-process)
        _client = TestClient(app)
    return _client


def call_api(path: str, params: dict | None = None) -> dict:
    """GET an endpoint of the running sandbox app. Writes (POST etc.) are not available."""
    if not path.startswith("/"):
        path = "/" + path
    import os
    os.environ["COLLECTPRO_DB"] = str(settings.sandbox_db)   # the app reads this per request
    os.environ["COLLECTPRO_LOG"] = str(settings.sandbox_log)
    started = time.perf_counter()
    resp = _api_client().get(path, params=params or {})
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    try:
        body = resp.json()
    except ValueError:
        body = resp.text[:2000]
    if isinstance(body, dict) and isinstance(body.get("entries"), list) and len(body["entries"]) > 40:
        body = {**body, "entries": body["entries"][:40], "entries_truncated": True}
    if isinstance(body, list) and len(body) > 60:
        body = body[:60] + [{"truncated": True}]
    return {"status": resp.status_code, "latency_ms": elapsed, "body": body}


# ---------- source code ----------

def _safe_path(rel: str) -> Path:
    base = settings.sandbox_dir.resolve()
    p = (base / rel).resolve()
    if base not in p.parents and p != base:
        raise ToolError("path is outside the sandbox")
    if any(part in BLOCKED_PARTS for part in p.relative_to(base).parts):
        raise ToolError("path is not readable (data, logs and environments are excluded)")
    if SECRET_NAMES.search(p.name):
        raise ToolError("secret files are never read")
    return p


def _source_files():
    base = settings.sandbox_dir
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base)
        if p.is_file() and not any(part in BLOCKED_PARTS for part in rel.parts) \
                and p.suffix in {".py", ".md", ".toml", ".txt", ".cfg", ".ini", ".json", ".yaml", ".yml"} \
                and "egg-info" not in str(rel):
            yield p, rel


def search_code(pattern: str) -> dict:
    """Regex search over the sandbox source, tests and docs."""
    try:
        rx = re.compile(pattern, re.I)
    except re.error as exc:
        raise ToolError(f"invalid regex: {exc}") from exc
    hits = []
    for p, rel in _source_files():
        for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            if rx.search(line):
                hits.append(f"{rel}:{n}: {line.strip()[:200]}")
                if len(hits) >= MAX_LINES:
                    return {"matches": hits, "truncated": True}
    return {"matches": hits, "truncated": False}


def list_files() -> dict:
    return {"files": [str(rel) for _, rel in _source_files()]}


def read_file(path: str, start_line: int = 1, end_line: int = 400) -> dict:
    p = _safe_path(path)
    if not p.exists():
        raise ToolError(f"file not found: {path}")
    lines = p.read_text(errors="replace").splitlines()
    start = max(1, int(start_line))
    end = min(len(lines), int(end_line))
    numbered = "\n".join(f"{i:4d}  {lines[i - 1]}" for i in range(start, end + 1))
    return {"path": path, "total_lines": len(lines), "content": numbered}


def read_business_rules() -> dict:
    p = settings.sandbox_dir / "docs" / "business_rules.md"
    return {"content": p.read_text() if p.exists() else "(no business rules document found)"}
