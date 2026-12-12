"""Tool registry: each action the agent can take is a function plus a JSON schema.

The schema is sent to the model; the same schema validates the model's arguments before the
policy layer and the handler see them (models can produce malformed input, and we never act on it).
"""
from dataclasses import dataclass
from typing import Any, Callable

# How a tool affects the turn:
#   "continue"  the agent keeps working after the result
#   "wait"      the turn ends; we wait for a human (answer, approval, merge...)
#   "end"       the case reaches a terminal state for now (closed, escalated)
CONTINUE, WAIT, END = "continue", "wait", "end"


@dataclass
class Ctx:
    request_id: int
    run_id: int | None = None


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict
    handler: Callable[..., dict]
    control: str = CONTINUE
    evidence: bool = False     # store the result as evidence (investigation tools)


TOOLS: dict[str, ToolSpec] = {}


def tool(name: str, description: str, properties: dict, required: list[str] | None = None,
         control: str = CONTINUE, evidence: bool = False):
    def wrap(fn):
        TOOLS[name] = ToolSpec(
            name=name, description=description,
            schema={"type": "object", "properties": properties, "required": required or [],
                    "additionalProperties": False},
            handler=fn, control=control, evidence=evidence,
        )
        return fn
    return wrap


def _first_sentence(text: str) -> str:
    end = text.find(". ")
    return text if end < 0 else text[:end + 1]


def api_tools(names: list[str] | None = None, compact: bool = False) -> list[dict]:
    """Tool definitions for the model. compact=True keeps only the first sentence of each description."""
    chosen = [TOOLS[n] for n in names if n in TOOLS] if names else list(TOOLS.values())
    return [{"name": t.name, "description": _first_sentence(t.description) if compact else t.description,
             "input_schema": t.schema} for t in chosen]


# ---------- argument validation (a small JSON-schema subset) ----------

_TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def _check(value: Any, schema: dict, path: str, errors: list[str]) -> None:
    expected = schema.get("type")
    if expected:
        py = _TYPES[expected]
        if expected in ("integer", "number") and isinstance(value, bool):
            errors.append(f"{path}: expected {expected}")
            return
        if not isinstance(value, py):
            errors.append(f"{path}: expected {expected}, got {type(value).__name__}")
            return
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: must be one of {schema['enum']}")
    if expected == "object":
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}.{req}: required")
        if schema.get("additionalProperties") is False:
            for k in value:
                if k not in props:
                    errors.append(f"{path}.{k}: unknown field")
        for k, v in value.items():
            if k in props:
                _check(v, props[k], f"{path}.{k}", errors)
    if expected == "array" and "items" in schema:
        for i, item in enumerate(value):
            _check(item, schema["items"], f"{path}[{i}]", errors)


def validate(name: str, args: Any) -> list[str]:
    if name not in TOOLS:
        return [f"unknown tool '{name}'"]
    errors: list[str] = []
    _check(args, TOOLS[name].schema, "input", errors)
    return errors
