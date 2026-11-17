"""Template parsing (LLD-03, PRM-02, Q1).

Grammar:
    template  := ( literal | escape | variable )*
    escape    := "\\{{"                     -> literal "{{"
    variable  := "{{" WS* name WS* "}}"     WS is space or tab
    name      := [A-Za-z_][A-Za-z0-9_]*
    error     := "{{" not followed by a valid name and "}}"

Text is kept byte-exact (PRM-01): nothing is trimmed or normalized.
Error messages carry offsets only, never template text (it may be sensitive).
"""

import re
from dataclasses import dataclass

from optimizer.domain.common.errors import DomainError

_OPEN = "{{"
_CLOSE = "}}"
_ESCAPE = "\\{{"
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_WS = " \t"


class TemplateSyntaxError(DomainError):
    code = "template_syntax"

    def __init__(self, offset: int, reason: str) -> None:
        super().__init__(f"template syntax error at offset {offset}: {reason}")
        self.offset = offset
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Literal:
    text: str


@dataclass(frozen=True, slots=True)
class Variable:
    name: str
    offset: int


type Segment = Literal | Variable


@dataclass(frozen=True, slots=True)
class ParsedTemplate:
    text: str
    segments: tuple[Segment, ...]

    @property
    def variables(self) -> frozenset[str]:
        return frozenset(s.name for s in self.segments if isinstance(s, Variable))


def parse_template(text: str) -> ParsedTemplate:
    """Parse ``text`` into literal and variable segments, or raise TemplateSyntaxError."""
    segments: list[Segment] = []
    literal: list[str] = []
    i, n = 0, len(text)

    while i < n:
        if text.startswith(_ESCAPE, i):
            literal.append(_OPEN)
            i += len(_ESCAPE)
        elif text.startswith(_OPEN, i):
            name, end = _read_variable(text, i)
            if literal:
                segments.append(Literal("".join(literal)))
                literal.clear()
            segments.append(Variable(name=name, offset=i))
            i = end
        else:
            literal.append(text[i])
            i += 1

    if literal:
        segments.append(Literal("".join(literal)))
    return ParsedTemplate(text=text, segments=tuple(segments))


def _read_variable(text: str, start: int) -> tuple[str, int]:
    """Read ``{{ name }}`` at ``start``. Returns the name and the index just after ``}}``."""
    j = _skip_ws(text, start + len(_OPEN))
    match = _NAME.match(text, j)
    if match is None:
        raise TemplateSyntaxError(start, "expected a variable name after '{{'")
    k = _skip_ws(text, match.end())
    if not text.startswith(_CLOSE, k):
        raise TemplateSyntaxError(start, "expected '}}' to close the variable")
    return match.group(), k + len(_CLOSE)


def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in _WS:
        i += 1
    return i
