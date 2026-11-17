"""Canonical JSON: one exact byte encoding per value, used for content hashing.

Design: docs/design/03-low-level-design.md#lld-18-context-hashing (PAT-12).
Two values that are equal as JSON always produce the same bytes, on any machine.
"""

import json
import math

type JsonValue = bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None


class CanonicalJsonError(ValueError):
    """The value can't be encoded canonically (not JSON-compatible, or not finite)."""


def canonical_json(value: JsonValue) -> bytes:
    """Encode ``value`` as canonical JSON bytes.

    Rules: keys sorted, no whitespace, UTF-8 (non-ASCII kept as is),
    NaN and Infinity rejected, only JSON types (dict keys must be str).
    """
    _check(value)
    try:
        text = json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise CanonicalJsonError(str(exc)) from exc
    return text.encode("utf-8")


def _check(value: object, path: str = "$") -> None:
    """Reject what json.dumps would silently coerce: non-str keys and tuples."""
    if value is None or isinstance(value, bool | int | str):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CanonicalJsonError(f"{path}: {value!r} is not a finite number")
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            _check(item, f"{path}[{i}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalJsonError(f"{path}: key {key!r} is not a string")
            _check(item, f"{path}.{key}")
        return
    raise CanonicalJsonError(f"{path}: {type(value).__name__} is not a JSON type")
