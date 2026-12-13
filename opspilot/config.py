"""All settings in one place. Every value can be overridden with an environment variable."""
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader: KEY=VALUE lines; real environment variables win. Values are never logged."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


_load_dotenv(ROOT / ".env")

DEFAULT_MODELS = {
    "groq": "openai/gpt-oss-120b",
    "gemini": "gemini-3.5-flash-lite",
    "anthropic": "claude-opus-5-5",
    "scripted": "scripted",
}


def _default_backend() -> str:
    if os.environ.get("OPSPILOT_LLM"):
        return os.environ["OPSPILOT_LLM"]
    if os.environ.get("GROQ_API_KEY"):
        return "groq"
    if os.environ.get("GEMINI_API_KEY"):
        return "gemini"
    return "anthropic"


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass
class Settings:
    # Where OpsPilot keeps its own state (never the sandbox's data).
    data_dir: Path = field(default_factory=lambda: Path(_env("OPSPILOT_DATA", str(ROOT / "opspilot_data"))))

    # The application under investigation.
    sandbox_dir: Path = field(default_factory=lambda: Path(_env("OPSPILOT_SANDBOX", str(ROOT / "sandbox"))))
    # The sandbox's tests run with the same Python as OpsPilot (one environment for everything).
    sandbox_python: Path = field(default_factory=lambda: Path(_env("OPSPILOT_SANDBOX_PYTHON", sys.executable)))

    sandbox_db: Path = field(default_factory=lambda: Path(_env(
        "OPSPILOT_SANDBOX_DB", str(ROOT / "sandbox" / "data" / "collectpro.db"))))
    sandbox_log: Path = field(default_factory=lambda: Path(_env(
        "OPSPILOT_SANDBOX_LOG", str(ROOT / "sandbox" / "logs" / "app.log"))))

    # LLM backend: "groq", "gemini", "anthropic", or "scripted" (replays canned decisions: tests, offline demo).
    # Defaults to groq when GROQ_API_KEY is set, or gemini when GEMINI_API_KEY is set.
    llm_backend: str = field(default_factory=_default_backend)
    model: str = field(default_factory=lambda: _env("OPSPILOT_MODEL", DEFAULT_MODELS.get(_default_backend(), "")))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL", DEFAULT_MODELS["gemini"]))
    # Effort per job: the cost/latency lever. Reasoning-heavy work gets more effort.
    effort_agent: str = field(default_factory=lambda: _env("OPSPILOT_EFFORT_AGENT", "high"))
    effort_light: str = field(default_factory=lambda: _env("OPSPILOT_EFFORT_LIGHT", "low"))

    # Context budget. "compact" trims prompts for small rate limits (Groq free tier: 8k tokens/minute).
    compact: bool = field(default_factory=lambda: _env("OPSPILOT_COMPACT", "1" if _default_backend() == "groq" else "0") == "1")
    max_prompt_tokens: int = int(_env("OPSPILOT_MAX_PROMPT_TOKENS", "5200"))
    max_output_tokens: int = int(_env("OPSPILOT_MAX_OUTPUT_TOKENS", "2000"))
    # Total seconds one model call may spend waiting on provider rate limits. Short on the server so a
    # case is not held for long; the worker retries later. Live evals raise it.
    max_rate_wait: float = float(_env("OPSPILOT_MAX_RATE_WAIT", "90"))

    # Guardrails (enforced in code by agent/policies.py and agent/loop.py).
    max_steps_per_turn: int = int(_env("OPSPILOT_MAX_STEPS", "16"))
    max_fix_attempts: int = int(_env("OPSPILOT_MAX_FIX_ATTEMPTS", "3"))
    max_case_cost_usd: float = float(_env("OPSPILOT_MAX_CASE_COST", "3.0"))
    tool_timeout_s: int = int(_env("OPSPILOT_TOOL_TIMEOUT", "120"))

    branch_prefix: str = field(default_factory=lambda: _env("OPSPILOT_BRANCH_PREFIX", "opspilot"))

    # Opening a real GitHub PR is an outward-facing action, so it is off unless enabled.
    push_prs: bool = _env("OPSPILOT_PUSH_PRS", "0") == "1"

    # Fault injection for demos and evals ("We may deliberately introduce failures").
    # Comma-separated: fail_tests_once, tool_error:<tool>, llm_garbage_once
    faults: str = field(default_factory=lambda: _env("OPSPILOT_FAULTS", ""))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "opspilot.db"


    @property
    def worktrees_dir(self) -> Path:
        return self.data_dir / "worktrees"

    @property
    def prs_dir(self) -> Path:
        return self.data_dir / "prs"


settings = Settings()


# USD per million tokens. Used for the cost column in audit_log.
# Groq prices are approximate list prices; check console.groq.com for current values.
PRICES = {
    "openai/gpt-oss-120b": {"input": 0.15, "output": 0.75, "cache_read": 0.075, "cache_write": 0.15},
    "openai/gpt-oss-20b": {"input": 0.10, "output": 0.50, "cache_read": 0.05, "cache_write": 0.10},
    "llama-3.3-70b-versatile": {"input": 0.59, "output": 0.79, "cache_read": 0.59, "cache_write": 0.59},
    "llama-3.1-8b-instant": {"input": 0.05, "output": 0.08, "cache_read": 0.05, "cache_write": 0.05},
    "gemini-3.5-flash-lite": {"input": 0.10, "output": 0.40, "cache_read": 0.025, "cache_write": 0.10},
    "claude-opus-5-5": {"input": 4.00, "output": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-sonnet-5-5": {"input": 2.00, "output": 10.00, "cache_read": 0.10, "cache_write": 2.50},
    "claude-haiku-5-5": {"input": 0.10, "output": 0.50, "cache_read": 0.01, "cache_write": 0.125},
}
