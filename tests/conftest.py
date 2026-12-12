"""Every test gets a fresh OpsPilot database and a private copy of the sandbox DB and log,
so approvals that change settings never touch the real sandbox."""
import shutil
import subprocess

import pytest

from opspilot import faults, knowledge, llm, store
from opspilot.config import ROOT, settings


@pytest.fixture(autouse=True)
def env(tmp_path):
    src_db = ROOT / "sandbox" / "data" / "collectpro.db"
    src_log = ROOT / "sandbox" / "logs" / "app.log"
    if not src_db.exists():
        pytest.skip("seed the sandbox first: cd sandbox && python -m collectpro.seed")
    settings.llm_backend = "scripted"     # tests never call a real model, even if .env has a key
    saved = (settings.data_dir, settings.sandbox_db, settings.sandbox_log, settings.branch_prefix)
    settings.branch_prefix = "opspilot-test"
    settings.data_dir = tmp_path / "opspilot"
    settings.sandbox_db = tmp_path / "collectpro.db"
    settings.sandbox_log = tmp_path / "app.log"
    shutil.copy(src_db, settings.sandbox_db)
    shutil.copy(src_log, settings.sandbox_log)
    store.init_db()
    knowledge.ingest_sandbox_docs()
    faults.set_faults([])
    yield tmp_path
    llm.set_llm(None)
    _cleanup_git(settings.worktrees_dir)
    settings.data_dir, settings.sandbox_db, settings.sandbox_log, settings.branch_prefix = saved


def _cleanup_git(worktrees_dir):
    """Remove the worktrees and opspilot-test/* branches a test created in the real repo."""
    git = lambda *a: subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)  # noqa: E731
    if worktrees_dir.exists():
        for wt in worktrees_dir.iterdir():
            git("worktree", "remove", "--force", str(wt))
    git("worktree", "prune")
    for b in git("branch", "--list", "opspilot-test/*", "--format=%(refname:short)").stdout.split():
        git("branch", "-D", b)


def script(*steps):
    """Install a ScriptedLLM that replays these steps."""
    s = llm.ScriptedLLM(list(steps))
    llm.set_llm(s)
    return s


def q(sql, params=()):
    with store.db() as conn:
        return store.rows(conn, sql, params)
