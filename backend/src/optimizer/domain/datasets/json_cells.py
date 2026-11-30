"""Strict JSON parsing for CSV cells (DS-01, DS-03).

Stricter than ``json.loads``: NaN/Infinity and duplicate object keys are errors,
because both would make content hashes and comparisons ambiguous.
"""

import json
from typing import cast

from optimizer.domain.common.canonical_json import JsonValue


class JsonCellError(ValueError):
    """A cell isn't the JSON it should be. The reason never quotes the cell."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def loads_strict(text: str) -> JsonValue:
    def reject_constant(name: str) -> None:
        raise JsonCellError(f"{name} is not allowed in JSON")

    def unique_keys(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
        result: dict[str, JsonValue] = {}
        for key, value in pairs:
            if key in result:
                raise JsonCellError(f"duplicate key {key!r}")
            result[key] = value
        return result

    try:
        value = json.loads(text, parse_constant=reject_constant, object_pairs_hook=unique_keys)
    except json.JSONDecodeError as exc:
        raise JsonCellError(f"invalid JSON at char {exc.pos}: {exc.msg}") from exc
    return cast(JsonValue, value)


def json_type_name(value: JsonValue) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    return "object"


def parse_file_paths(cell: str) -> tuple[str, ...]:
    """``file_paths_json``: empty cell means no files, else a JSON array of non-empty strings."""
    if not cell.strip():
        return ()
    value = loads_strict(cell)
    if not isinstance(value, list):
        raise JsonCellError(f"expected a JSON array of strings, got {json_type_name(value)}")
    for i, item in enumerate(value):
        if not isinstance(item, str) or not item:
            raise JsonCellError(f"item [{i}] must be a non-empty string")
    return tuple(cast(list[str], value))


def parse_variables(cell: str) -> dict[str, JsonValue]:
    """``variables_json``: empty cell means no variables, else a JSON object."""
    if not cell.strip():
        return {}
    value = loads_strict(cell)
    if not isinstance(value, dict):
        raise JsonCellError(f"expected a JSON object, got {json_type_name(value)}")
    return value
