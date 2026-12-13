"""Knowledge base: business rules, product docs, resolved cases, PRDs and human feedback.

"Learning" here means retrieval, not model training: past cases and corrections are found by
full-text search (SQLite FTS5) and shown to the agent. Each item has a priority and can be
superseded, so authoritative and newer sources win over older ones. See docs/07-workflows.md (G).
"""
import re

from . import store
from .config import settings

PRIORITY = {"business_rule": 100, "feedback": 90, "product_doc": 70, "prd": 60, "resolved_case": 50}


def _split_sections(text: str) -> list[tuple[str, str]]:
    sections, title, buf = [], None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if title:
                sections.append((title, "\n".join(buf).strip()))
            title, buf = line[3:].strip(), []
        elif title:
            buf.append(line)
    if title:
        sections.append((title, "\n".join(buf).strip()))
    return sections


def ingest_sandbox_docs() -> int:
    """Load business rules (one item per rule) and the product overview. Idempotent."""
    added = 0
    docs = settings.sandbox_dir / "docs"
    with store.db() as conn:
        for fname, kind in [("business_rules.md", "business_rule"), ("product_overview.md", "product_doc")]:
            p = docs / fname
            if not p.exists():
                continue
            for title, body in _split_sections(p.read_text()):
                exists = store.row(conn, "SELECT id FROM knowledge_items WHERE source = ? AND title = ?",
                                   (f"sandbox/docs/{fname}", title))
                if exists:
                    continue
                store.insert(conn, "knowledge_items", kind=kind, title=title, body=body,
                             source=f"sandbox/docs/{fname}", priority=PRIORITY[kind], valid_from=store.now())
                added += 1
    return added


def add_item(conn, kind: str, title: str, body: str, source: str, request_id: int | None = None,
             supersedes: int | None = None) -> int:
    new_id = store.insert(conn, "knowledge_items", kind=kind, title=title, body=body, source=source,
                          priority=PRIORITY.get(kind, 50), valid_from=store.now(), request_id=request_id)
    if supersedes:
        store.update(conn, "knowledge_items", supersedes, superseded_by=new_id)
    return new_id


_STOP = {"the", "and", "for", "are", "not", "is", "our", "you", "your", "this", "that", "with", "from", "please",
         "fix", "need", "want", "some", "any", "all", "can", "has", "have", "was", "were", "been", "being", "its",
         "how", "what", "why", "when", "there", "they", "them", "very", "into", "about", "able", "showing", "show"}


def _words(text: str) -> set[str]:
    return {w[:-1] if w.endswith("s") and len(w) > 4 else w
            for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in _STOP}


def similar_requests(conn, request_id: int, text: str, limit: int = 3, threshold: float = 0.5) -> list[dict]:
    """Other cases whose title/first message share most of this request's key words: duplicate candidates.
    Score = shared key words / key words of the shorter of the two texts."""
    mine = _words(text)
    if len(mine) < 2:
        return []
    out = []
    for r in conn.execute("""SELECT r.id, r.title, r.status, r.type, u.name AS requester,
                                    (SELECT text FROM messages m WHERE m.request_id = r.id ORDER BY m.id LIMIT 1) AS first
                             FROM requests r JOIN users u ON u.id = r.requester_id
                             WHERE r.id != ? AND r.duplicate_of IS NULL ORDER BY r.id DESC LIMIT 200""", (request_id,)):
        theirs = _words(f"{r['title']} {r['first'] or ''}")
        if not theirs:
            continue
        score = len(mine & theirs) / min(len(mine), len(theirs))
        if score >= threshold:
            out.append({"id": r["id"], "title": r["title"], "status": r["status"], "type": r["type"],
                        "requester": r["requester"], "score": round(score, 2)})
    return sorted(out, key=lambda x: -x["score"])[:limit]


def _fts_query(text: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9]+", text.lower()) if len(w) > 2]
    return " OR ".join(dict.fromkeys(words)) if words else ""


def search(query: str, limit: int = 6, kinds: list[str] | None = None, conn=None) -> list[dict]:
    q = _fts_query(query)
    if not q:
        return []
    sql = """
        SELECT k.id, k.kind, k.title, substr(k.body, 1, 700) AS body, k.source, k.priority,
               k.valid_from, k.request_id, bm25(knowledge_fts) AS score
        FROM knowledge_fts JOIN knowledge_items k ON k.id = knowledge_fts.rowid
        WHERE knowledge_fts MATCH ? AND k.superseded_by IS NULL
    """
    params: list = [q]
    if kinds:
        sql += f" AND k.kind IN ({','.join('?' for _ in kinds)})"
        params += kinds
    sql += " ORDER BY score - (k.priority / 100.0) LIMIT ?"   # relevance, nudged by authority
    params.append(limit)
    if conn is not None:
        return store.rows(conn, sql, tuple(params))
    with store.db() as c:
        return store.rows(c, sql, tuple(params))
