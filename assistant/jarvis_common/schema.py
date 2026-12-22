"""A deliberately small JSON-schema checker.

The gate must be able to reject malformed input without trusting anything the model
sent, so this supports only the keywords our tools use and treats an unknown schema
type as a programming error instead of silently passing it.
"""

from __future__ import annotations

from typing import Any


class SchemaError(ValueError):
    """The arguments don't match the tool's schema."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


_TYPES = {
    "string": lambda v: isinstance(v, str),
    "integer": _is_int,
    "number": lambda v: _is_int(v) or (isinstance(v, float) and v == v and abs(v) != float("inf")),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
}


def validate(value: Any, schema: dict, path: str = "input") -> None:
    kind = schema["type"]
    if not _TYPES[kind](value):
        raise SchemaError(f"{path} must be of type {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaError(f"{path} must be one of {schema['enum']}")
    if kind == "string":
        if len(value) > schema.get("maxLength", 20_000):
            raise SchemaError(f"{path} is too long")
        if len(value) < schema.get("minLength", 0):
            raise SchemaError(f"{path} is too short")
    elif kind in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaError(f"{path} must be at least {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaError(f"{path} must be at most {schema['maximum']}")
    elif kind == "array":
        if len(value) > schema.get("maxItems", 200):
            raise SchemaError(f"{path} has too many items")
        if len(value) < schema.get("minItems", 0):
            raise SchemaError(f"{path} has too few items")
        for index, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{index}]")
    elif kind == "object":
        properties = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                raise SchemaError(f"{path}.{name} is required")
        for name, item in value.items():
            if name not in properties:
                raise SchemaError(f"{path}.{name} is not a known field")
            validate(item, properties[name], f"{path}.{name}")


def obj(required: list[str] | None = None, **properties: dict) -> dict:
    """Shorthand for a closed object schema."""
    return {
        "type": "object",
        "properties": properties,
        "required": required if required is not None else list(properties),
        "additionalProperties": False,
    }
