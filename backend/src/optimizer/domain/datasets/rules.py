"""Validation rules (LLD-04, DS-01 to DS-04, PRM-03, PAT-07 Specification).

Each rule checks one thing and returns issues; it never raises for bad input.
Row rules see one row, dataset rules see the whole file. Messages name rows,
columns, JSON paths and variable names, never cell content (CLAUDE.md).

Not here yet: FileReferenceRule and RequestSizeRule need the storage port (LLD-05).
"""

from collections import Counter
from dataclasses import dataclass, field
from typing import Protocol

from optimizer.domain.common.errors import Severity, ValidationIssue
from optimizer.domain.datasets.cases import ExpectedOutput, OutputFormat
from optimizer.domain.datasets.csv_parser import (
    CSV_COLUMNS,
    EXPECTED,
    FILE_PATHS,
    VARIABLES,
    ParsedDataset,
    RawRow,
)
from optimizer.domain.datasets.json_cells import JsonCellError, parse_file_paths, parse_variables
from optimizer.domain.prompts.renderer import check_variables
from optimizer.domain.prompts.template import ParsedTemplate

DEFAULT_MAX_ROWS = 500
HARD_MAX_ROWS = 2000
_MAX_ROWS_LISTED = 10


@dataclass(frozen=True, slots=True)
class DatasetLimits:
    """Effective limits for one validation (Q9: rows default 500, hard max 2,000)."""

    max_rows: int = DEFAULT_MAX_ROWS

    def __post_init__(self) -> None:
        if not 1 <= self.max_rows <= HARD_MAX_ROWS:
            raise ValueError(f"max_rows must be between 1 and {HARD_MAX_ROWS}")


@dataclass(frozen=True, slots=True)
class ValidationContext:
    system: ParsedTemplate
    user: ParsedTemplate
    limits: DatasetLimits = field(default_factory=DatasetLimits)

    @property
    def template_variables(self) -> frozenset[str]:
        """Variables used in either layer (Q2: system instructions may use them too)."""
        return self.system.variables | self.user.variables


class RowRule(Protocol):
    def check(self, row: RawRow, ctx: ValidationContext) -> list[ValidationIssue]: ...


class DatasetRule(Protocol):
    def check(self, dataset: ParsedDataset, ctx: ValidationContext) -> list[ValidationIssue]: ...


def _sentence(reason: str) -> str:
    """Capitalize the first letter only (str.capitalize would lowercase 'JSON')."""
    return reason[:1].upper() + reason[1:] + "."


def _rows_text(rows: list[int]) -> str:
    shown = ", ".join(str(r) for r in rows[:_MAX_ROWS_LISTED])
    more = len(rows) - _MAX_ROWS_LISTED
    return shown + (f" and {more} more" if more > 0 else "")


# ---------- Dataset rules ----------


class HeaderContractRule:
    """DS-01: exactly the three columns, each once, in any order."""

    def check(self, dataset: ParsedDataset, ctx: ValidationContext) -> list[ValidationIssue]:
        issues: list[ValidationIssue] = []
        allowed = ", ".join(f"`{c}`" for c in CSV_COLUMNS)
        for name, count in Counter(dataset.header).items():
            if count > 1:
                issues.append(
                    ValidationIssue(
                        code="duplicate_column",
                        message=f"Column `{name}` appears {count} times.",
                        hint="Keep one column with this name.",
                        column=name,
                    )
                )
        for name in dict.fromkeys(dataset.header):
            if name in CSV_COLUMNS:
                continue
            hint = f"Only {allowed} are allowed."
            if name.strip() in CSV_COLUMNS:
                hint = f"Remove the spaces around `{name.strip()}`."
            issues.append(
                ValidationIssue(
                    code="unknown_column",
                    message=f"Unknown column `{name}`.",
                    hint=hint,
                    column=name,
                )
            )
        for name in CSV_COLUMNS:
            if name not in dataset.header:
                issues.append(
                    ValidationIssue(
                        code="missing_column",
                        message=f"Required column `{name}` is missing.",
                        hint=f"The header must contain exactly {allowed}.",
                        column=name,
                    )
                )
        return issues


class RowLimitRule:
    """DS-03: at least one row, at most the configured limit."""

    def check(self, dataset: ParsedDataset, ctx: ValidationContext) -> list[ValidationIssue]:
        count, limit = len(dataset.rows), ctx.limits.max_rows
        if count == 0:
            return [
                ValidationIssue(
                    code="no_rows",
                    message="The CSV has a header but no data rows.",
                    hint="Add at least one case.",
                )
            ]
        if count > limit:
            return [
                ValidationIssue(
                    code="too_many_rows",
                    message=f"{count:,} rows exceed the limit of {limit:,}.",
                    hint="Split the dataset or raise the row limit (up to the hard maximum).",
                )
            ]
        return []


class UnusedVariablesRule:
    """PRM-03: variables supplied in rows that no template uses (warning)."""

    def check(self, dataset: ParsedDataset, ctx: ValidationContext) -> list[ValidationIssue]:
        counts: Counter[str] = Counter()
        for row in dataset.rows:
            try:
                values = parse_variables(row.get(VARIABLES))
            except JsonCellError:
                continue
            counts.update(check_variables(ctx.template_variables, values).unused)
        return [
            ValidationIssue(
                code="unused_variable",
                message=f"`{name}` is supplied in {n} row(s) but isn't used by the template.",
                hint=f"Remove it from `{VARIABLES}`, or use {{{{{name}}}}} in the prompt.",
                severity=Severity.WARNING,
                column=VARIABLES,
            )
            for name, n in sorted(counts.items())
        ]


class MixedFormatRule:
    """DS-08: most expected outputs are JSON but some aren't (warning)."""

    def check(self, dataset: ParsedDataset, ctx: ValidationContext) -> list[ValidationIssue]:
        rows = [r for r in dataset.rows if r.get(EXPECTED).strip()]
        if not rows:
            return []
        text_rows = [
            r.row_number
            for r in rows
            if ExpectedOutput.from_raw(r.get(EXPECTED)).format is OutputFormat.TEXT
        ]
        json_share = 1 - len(text_rows) / len(rows)
        if not text_rows or json_share < 0.5:
            return []
        return [
            ValidationIssue(
                code="mixed_output_format",
                message=(
                    f"{json_share:.0%} of expected outputs are JSON. "
                    f"Rows {_rows_text(text_rows)} aren't."
                ),
                hint="Check these rows for a JSON syntax error, or make all outputs text.",
                severity=Severity.WARNING,
                column=EXPECTED,
            )
        ]


# ---------- Row rules ----------


class RowShapeRule:
    """Every row has exactly as many fields as the header."""

    def check(self, row: RawRow, ctx: ValidationContext) -> list[ValidationIssue]:
        expected = len(CSV_COLUMNS)
        if row.field_count == expected:
            return []
        return [
            ValidationIssue(
                code="field_count",
                message=f"Row has {row.field_count} fields, the header has {expected}.",
                hint="Quote values that contain commas, and check for missing separators.",
                row=row.row_number,
            )
        ]


class FilePathsJsonRule:
    """DS-01, DS-03: optional JSON array of relative paths."""

    def check(self, row: RawRow, ctx: ValidationContext) -> list[ValidationIssue]:
        try:
            parse_file_paths(row.get(FILE_PATHS))
        except JsonCellError as exc:
            return [
                ValidationIssue(
                    code="invalid_file_paths",
                    message=_sentence(exc.reason),
                    hint=(
                        'Use a JSON array of relative paths, e.g. ["docs/a.pdf"], '
                        "or leave it empty."
                    ),
                    row=row.row_number,
                    column=FILE_PATHS,
                )
            ]
        return []


class VariablesJsonRule:
    """DS-01, DS-03: optional JSON object of template variables."""

    def check(self, row: RawRow, ctx: ValidationContext) -> list[ValidationIssue]:
        try:
            parse_variables(row.get(VARIABLES))
        except JsonCellError as exc:
            return [
                ValidationIssue(
                    code="invalid_variables",
                    message=_sentence(exc.reason),
                    hint='Use a JSON object, e.g. {"customer_name": "Acme"}, or leave it empty.',
                    row=row.row_number,
                    column=VARIABLES,
                )
            ]
        return []


class ExpectedOutputRule:
    """DS-01, DS-03: a non-empty golden result."""

    def check(self, row: RawRow, ctx: ValidationContext) -> list[ValidationIssue]:
        if row.get(EXPECTED).strip():
            return []
        return [
            ValidationIssue(
                code="empty_expected_output",
                message="Empty value. A golden result is required.",
                hint="Fill in the expected output for this case.",
                row=row.row_number,
                column=EXPECTED,
            )
        ]


class VariableResolutionRule:
    """DS-03, PRM-03: every template variable has a non-null value in the row."""

    def check(self, row: RawRow, ctx: ValidationContext) -> list[ValidationIssue]:
        try:
            values = parse_variables(row.get(VARIABLES))
        except JsonCellError:
            return []  # reported by VariablesJsonRule
        missing = check_variables(ctx.template_variables, values).missing
        if not missing:
            return []
        names = ", ".join(f"{{{{{n}}}}}" for n in sorted(missing))
        return [
            ValidationIssue(
                code="missing_variable",
                message=f"Template uses {names} but this row doesn't define it (or it's null).",
                hint=f"Add the missing key(s) to `{VARIABLES}` with a non-null value.",
                row=row.row_number,
                column=VARIABLES,
            )
        ]
