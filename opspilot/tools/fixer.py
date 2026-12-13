"""Proposing, testing and submitting fixes, without ever touching the live checkout.

Every fix attempt gets its own git worktree on a new branch (opspilot/case-<id>-attempt-<n>-<random>).
Tests run there against a throwaway database. A pull request is opened for a human to review;
merging is not something OpsPilot can do. See docs/06-tools-and-safety.md.
"""
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from .. import faults
from ..config import ROOT, settings
from .investigate import BLOCKED_PARTS, ToolError

SANDBOX_REL = os.path.relpath(settings.sandbox_dir, ROOT)


def _git(*args: str, cwd: Path = ROOT, check: bool = True) -> str:
    res = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60)
    if check and res.returncode != 0:
        raise ToolError(f"git {' '.join(args[:2])} failed: {res.stderr.strip()[:500]}")
    return res.stdout


def _check_edit_path(rel: str) -> None:
    parts = Path(rel).parts
    if rel.startswith("/") or ".." in parts:
        raise ToolError(f"edit path must be relative to the sandbox: {rel}")
    if any(p in BLOCKED_PARTS for p in parts):
        raise ToolError(f"edits to {rel} are not allowed (data, logs, environments)")
    if not (rel.endswith(".py") or rel.endswith(".md")):
        raise ToolError(f"only .py and .md files may be edited: {rel}")


def apply_edits(sandbox_root: Path, edits: list[dict]) -> None:
    """Exact-text replacements. old_text must occur exactly once; empty old_text creates or appends."""
    for e in edits:
        rel, old, new = e["path"], e.get("old_text", ""), e["new_text"]
        _check_edit_path(rel)
        target = sandbox_root / rel
        if old == "":
            target.parent.mkdir(parents=True, exist_ok=True)
            existing = target.read_text() if target.exists() else ""
            sep = "" if not existing or existing.endswith("\n") else "\n"
            target.write_text(existing + sep + new)
            continue
        if not target.exists():
            raise ToolError(f"file not found: {rel}")
        text = target.read_text()
        count = text.count(old)
        if count != 1:
            raise ToolError(f"old_text must occur exactly once in {rel}; found {count} times")
        target.write_text(text.replace(old, new, 1))


def create_attempt_worktree(request_id: int, attempt_no: int, edits: list[dict], message: str) -> dict:
    # A random suffix keeps names unique even when case ids restart (fresh database, same repository):
    # branches from an earlier database must never block or be overwritten by a new attempt.
    name = f"case-{request_id}-attempt-{attempt_no}-{secrets.token_hex(3)}"
    branch = f"{settings.branch_prefix}/{name}"
    path = settings.worktrees_dir / name
    _git("worktree", "prune", check=False)   # forget worktrees whose folders were deleted
    settings.worktrees_dir.mkdir(parents=True, exist_ok=True)
    _git("worktree", "add", "-q", "-b", branch, str(path), "HEAD")
    sandbox_root = path / SANDBOX_REL
    try:
        apply_edits(sandbox_root, edits)
    except ToolError:
        _git("worktree", "remove", "--force", str(path), check=False)
        _git("branch", "-D", branch, check=False)
        raise
    _git("add", "-A", SANDBOX_REL, cwd=path)
    _git("-c", "user.name=OpsPilot", "-c", "user.email=opspilot@localhost",
         "commit", "-q", "-m", message, cwd=path)
    diff = _git("diff", "HEAD~1", "HEAD", "--", SANDBOX_REL, cwd=path)
    return {"branch": branch, "worktree": str(path), "diff": diff}


def run_tests(worktree: str, selection: str | None = None) -> dict:
    """Run the sandbox test suite inside the attempt's worktree with a temporary database."""
    sandbox_root = Path(worktree) / SANDBOX_REL
    if not sandbox_root.exists():
        raise ToolError("worktree not found; propose the fix again")
    if faults.is_on("tool_error:run_tests"):
        raise ToolError("injected fault: test runner unavailable")
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "COLLECTPRO_DB": f"{tmp}/test.db", "COLLECTPRO_LOG": f"{tmp}/test.log",
               "PYTHONDONTWRITEBYTECODE": "1"}
        cmd = [str(settings.sandbox_python), "-m", "pytest", "-q", "-p", "no:cacheprovider", "-W", "ignore"]
        if selection:
            cmd.append(selection)
        try:
            res = subprocess.run(cmd, cwd=sandbox_root, env=env, capture_output=True, text=True,
                                 timeout=settings.tool_timeout_s)
        except subprocess.TimeoutExpired:
            return {"passed": False, "exit_code": None, "output": "test run timed out"}
    output = (res.stdout + res.stderr)[-6000:]
    passed = res.returncode == 0
    if passed and faults.consume("fail_tests_once"):
        passed = False
        output += "\n[injected fault] FAILED tests/test_injected.py::test_environment - simulated failure"
    return {"passed": passed, "exit_code": res.returncode, "output": output}


_BRANCH_API = """
import json, sys
from fastapi.testclient import TestClient
from collectpro.main import app
resp = TestClient(app).get(sys.argv[1], params=json.loads(sys.argv[2]))
print(json.dumps({"status": resp.status_code, "body": resp.json()}))
"""


def call_api_on_branch(worktree: str, path: str, params: dict | None = None) -> dict:
    """GET an endpoint using the attempt's code against the real (read) data: does the symptom go away?"""
    import json
    sandbox_root = Path(worktree) / SANDBOX_REL
    if not sandbox_root.exists():
        raise ToolError("worktree not found")
    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "snapshot.db"
        shutil.copy(settings.sandbox_db, snapshot)          # the branch never touches live data
        env = {**os.environ, "COLLECTPRO_DB": str(snapshot), "COLLECTPRO_LOG": f"{tmp}/app.log"}
        res = subprocess.run([str(settings.sandbox_python), "-c", _BRANCH_API, path, json.dumps(params or {})],
                             cwd=sandbox_root, env=env, capture_output=True, text=True, timeout=60)
    if res.returncode != 0:
        raise ToolError(f"branch API call failed: {res.stderr.strip()[-800:]}")
    out = json.loads(res.stdout.strip().splitlines()[-1])
    body = out["body"]
    if isinstance(body, dict) and isinstance(body.get("entries"), list) and len(body["entries"]) > 20:
        body["entries"] = body["entries"][:20]
        body["entries_truncated"] = True
    return out


def open_pull_request(request_id: int, branch: str, worktree: str, title: str, body: str) -> dict:
    """Record a PR for human review. Pushing to GitHub happens only when explicitly enabled."""
    settings.prs_dir.mkdir(parents=True, exist_ok=True)
    pr_file = settings.prs_dir / f"case-{request_id}-{branch.rsplit('/', 1)[-1]}.md"
    diff = _git("diff", "HEAD~1", "HEAD", cwd=Path(worktree))
    pr_file.write_text(f"# {title}\n\nBranch: `{branch}`\n\n{body}\n\n## Diff\n\n```diff\n{diff}\n```\n")
    url = f"file://{pr_file}"
    if settings.push_prs and shutil.which("gh"):
        _git("push", "-u", "origin", branch, cwd=Path(worktree))
        res = subprocess.run(["gh", "pr", "create", "--head", branch, "--title", title, "--body", body],
                             cwd=worktree, capture_output=True, text=True, timeout=60)
        if res.returncode == 0:
            url = res.stdout.strip().splitlines()[-1]
    return {"url": url, "file": str(pr_file)}


def remove_worktree(worktree: str) -> None:
    _git("worktree", "remove", "--force", worktree, check=False)
