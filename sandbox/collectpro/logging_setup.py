"""Structured JSON-lines logging to logs/app.log."""
import json
import logging
import os
from pathlib import Path

from .timeutil import format_utc, now_utc

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_LOG = ROOT / "logs" / "app.log"


def log_path() -> Path:
    return Path(os.environ.get("COLLECTPRO_LOG", DEFAULT_LOG))


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": getattr(record, "ts", None) or format_utc(now_utc()),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        payload.update(getattr(record, "fields", {}))
        return json.dumps(payload)


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(f"collectpro.{name}")
    root = logging.getLogger("collectpro")
    if not root.handlers:
        p = log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(p)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    return logger


def log(logger: logging.Logger, level: int, msg: str, ts: str | None = None, **fields) -> None:
    logger.log(level, msg, extra={"fields": fields, "ts": ts})
