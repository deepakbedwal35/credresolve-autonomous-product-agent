"""Fault injection, so failures can be demonstrated on purpose (and tested).

Faults come from OPSPILOT_FAULTS or are set at runtime by an admin through the API:
  fail_tests_once     the next test run reports a failure
  tool_error:<tool>   every call to <tool> raises an error until cleared
  llm_garbage_once    the next LLM tool call arrives with invalid arguments
  llm_down_once       the next LLM call raises a connection error
"""
import threading

from .config import settings

_lock = threading.Lock()
_active: set[str] = {f.strip() for f in settings.faults.split(",") if f.strip()}


def set_faults(faults: list[str]) -> None:
    with _lock:
        _active.clear()
        _active.update(f.strip() for f in faults if f.strip())


def active() -> list[str]:
    with _lock:
        return sorted(_active)


def consume(name: str) -> bool:
    """True once for a one-shot fault, then it is cleared."""
    with _lock:
        if name in _active:
            _active.discard(name)
            return True
        return False


def is_on(name: str) -> bool:
    with _lock:
        return name in _active
