"""Strict, deterministic rendering (LLD-03, PRM-02, PRM-03).

| Value         | Rendered as                                   |
|---------------|-----------------------------------------------|
| string        | as is, no trimming                            |
| number, bool  | its JSON form (true, 3, 0.5)                  |
| object, array | canonical JSON                                |
| null, absent  | MissingVariableError: never an empty string   |
"""

from collections.abc import Mapping
from dataclasses import dataclass

from optimizer.domain.common.canonical_json import JsonValue, canonical_json
from optimizer.domain.common.errors import DomainError
from optimizer.domain.prompts.template import Literal, ParsedTemplate


class MissingVariableError(DomainError):
    code = "missing_variable"

    def __init__(self, names: tuple[str, ...]) -> None:
        super().__init__(f"missing value for variable(s): {', '.join(names)}")
        self.names = names


@dataclass(frozen=True, slots=True)
class VariableCheck:
    """PRM-03 for one row: what the template needs but the row lacks, and the reverse."""

    missing: frozenset[str]
    unused: frozenset[str]

    @property
    def ok(self) -> bool:
        return not self.missing


def check_variables(required: frozenset[str], values: Mapping[str, JsonValue]) -> VariableCheck:
    """Missing = required names that are absent or null. Unused = provided names not required."""
    missing = frozenset(name for name in required if values.get(name) is None)
    unused = frozenset(values) - required
    return VariableCheck(missing=missing, unused=unused)


def render_value(value: JsonValue) -> str:
    """Render one non-null value. Strings pass through; everything else is canonical JSON."""
    if isinstance(value, str):
        return value
    return canonical_json(value).decode("utf-8")


def render(template: ParsedTemplate, values: Mapping[str, JsonValue]) -> str:
    """Render ``template`` with ``values``. Reports every missing variable at once."""
    check = check_variables(template.variables, values)
    if not check.ok:
        raise MissingVariableError(tuple(sorted(check.missing)))
    parts: list[str] = []
    for segment in template.segments:
        if isinstance(segment, Literal):
            parts.append(segment.text)
        else:
            parts.append(render_value(values[segment.name]))
    return "".join(parts)
