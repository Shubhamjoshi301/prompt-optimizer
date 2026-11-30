"""Dataset validation pipeline (LLD-04 DatasetValidator, DS-03, DS-04, DS-08).

Composes the rules. If the header is broken, row rules are skipped: they would
only repeat the same problem on every row.
"""

from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Self

from optimizer.domain.common.errors import ValidationFailed, ValidationIssue
from optimizer.domain.datasets.cases import ExpectedOutput, OutputFormat
from optimizer.domain.datasets.csv_parser import EXPECTED, VARIABLES, ParsedDataset, parse_csv
from optimizer.domain.datasets.json_cells import JsonCellError, parse_variables
from optimizer.domain.datasets.rules import (
    DatasetRule,
    ExpectedOutputRule,
    FilePathsJsonRule,
    HeaderContractRule,
    MixedFormatRule,
    RowLimitRule,
    RowRule,
    RowShapeRule,
    UnusedVariablesRule,
    ValidationContext,
    VariableResolutionRule,
    VariablesJsonRule,
)


@dataclass(frozen=True, slots=True)
class FormatSummary:
    """DS-08: share of rows whose expected output is JSON, and variable names seen."""

    row_count: int
    json_count: int
    variable_names: tuple[str, ...]

    @property
    def json_share(self) -> float:
        return self.json_count / self.row_count if self.row_count else 0.0


@dataclass(frozen=True, slots=True)
class ValidationReport:
    issues: tuple[ValidationIssue, ...]
    format_summary: FormatSummary | None

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if i.is_blocking)

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(i for i in self.issues if not i.is_blocking)

    @property
    def is_runnable(self) -> bool:
        """DS-04: blocking errors prevent runs; warnings don't."""
        return not self.errors


class DatasetValidator:
    def __init__(self, row_rules: Sequence[RowRule], dataset_rules: Sequence[DatasetRule]) -> None:
        self._header_rule = HeaderContractRule()
        self._row_rules = tuple(row_rules)
        self._dataset_rules = tuple(dataset_rules)

    @classmethod
    def default(cls) -> Self:
        return cls(
            row_rules=[
                RowShapeRule(),
                FilePathsJsonRule(),
                VariablesJsonRule(),
                ExpectedOutputRule(),
                VariableResolutionRule(),
            ],
            dataset_rules=[RowLimitRule(), UnusedVariablesRule(), MixedFormatRule()],
        )

    def validate(self, dataset: ParsedDataset, ctx: ValidationContext) -> ValidationReport:
        header_issues = self._header_rule.check(dataset, ctx)
        if any(i.is_blocking for i in header_issues):
            return ValidationReport(issues=tuple(header_issues), format_summary=None)

        issues = list(header_issues)
        for dataset_rule in self._dataset_rules:
            issues.extend(dataset_rule.check(dataset, ctx))
        for row in dataset.rows:
            for row_rule in self._row_rules:
                issues.extend(row_rule.check(row, ctx))

        issues.sort(key=lambda i: (i.row or 0, i.column or "", i.code))
        return ValidationReport(issues=tuple(issues), format_summary=summarize(dataset))


def summarize(dataset: ParsedDataset) -> FormatSummary:
    json_count = 0
    names: set[str] = set()
    for row in dataset.rows:
        if ExpectedOutput.from_raw(row.get(EXPECTED)).format is OutputFormat.JSON:
            json_count += 1
        with suppress(JsonCellError):  # invalid JSON is reported by VariablesJsonRule
            names.update(parse_variables(row.get(VARIABLES)))
    return FormatSummary(
        row_count=len(dataset.rows), json_count=json_count, variable_names=tuple(sorted(names))
    )


def validate_csv(
    data: bytes, ctx: ValidationContext, validator: DatasetValidator | None = None
) -> tuple[ParsedDataset | None, ValidationReport]:
    """Parse and validate in one call. Unreadable files give a report, not an exception."""
    try:
        dataset = parse_csv(data)
    except ValidationFailed as exc:
        return None, ValidationReport(issues=exc.issues, format_summary=None)
    return dataset, (validator or DatasetValidator.default()).validate(dataset, ctx)
