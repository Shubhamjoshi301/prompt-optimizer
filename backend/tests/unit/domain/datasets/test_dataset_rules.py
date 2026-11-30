import pytest

from optimizer.domain.common.errors import Severity
from optimizer.domain.datasets.csv_parser import ParsedDataset, RawRow
from optimizer.domain.datasets.rules import (
    DatasetLimits,
    ExpectedOutputRule,
    FilePathsJsonRule,
    HeaderContractRule,
    MixedFormatRule,
    RowLimitRule,
    RowShapeRule,
    UnusedVariablesRule,
    ValidationContext,
    VariableResolutionRule,
    VariablesJsonRule,
)
from optimizer.domain.prompts.template import parse_template

COLS = ("file_paths_json", "variables_json", "expected_output")


def ctx(system: str = "", user: str = "", max_rows: int = 500) -> ValidationContext:
    return ValidationContext(
        system=parse_template(system),
        user=parse_template(user),
        limits=DatasetLimits(max_rows=max_rows),
    )


def row(n: int = 1, files: str = "", variables: str = "", expected: str = "x") -> RawRow:
    return RawRow(
        row_number=n,
        values=dict(zip(COLS, (files, variables, expected), strict=True)),
        field_count=3,
    )


def dataset(*rows: RawRow, header: tuple[str, ...] = COLS) -> ParsedDataset:
    return ParsedDataset(header=header, rows=rows, encoding="utf-8")


class TestHeaderContract:
    def test_exact_columns_in_any_order_pass(self) -> None:
        d = dataset(header=("expected_output", "file_paths_json", "variables_json"))
        assert HeaderContractRule().check(d, ctx()) == []

    def test_unknown_column(self) -> None:
        [issue] = HeaderContractRule().check(dataset(header=(*COLS, "notes")), ctx())
        assert (issue.code, issue.column) == ("unknown_column", "notes")
        assert "Only" in issue.hint

    def test_hint_for_padded_column_name(self) -> None:
        header = ("file_paths_json", " variables_json", "expected_output")
        issues = HeaderContractRule().check(dataset(header=header), ctx())
        assert [i.code for i in issues] == ["unknown_column", "missing_column"]
        assert "spaces" in issues[0].hint

    def test_missing_column(self) -> None:
        [issue] = HeaderContractRule().check(dataset(header=COLS[:2]), ctx())
        assert (issue.code, issue.column) == ("missing_column", "expected_output")

    def test_duplicate_column(self) -> None:
        issues = HeaderContractRule().check(dataset(header=(*COLS, "expected_output")), ctx())
        assert [i.code for i in issues] == ["duplicate_column"]


class TestRowLimit:
    def test_within_limit(self) -> None:
        assert RowLimitRule().check(dataset(row(1), row(2)), ctx(max_rows=2)) == []

    def test_over_limit(self) -> None:
        [issue] = RowLimitRule().check(dataset(row(1), row(2), row(3)), ctx(max_rows=2))
        assert issue.code == "too_many_rows"
        assert issue.message == "3 rows exceed the limit of 2."

    def test_no_rows(self) -> None:
        assert [i.code for i in RowLimitRule().check(dataset(), ctx())] == ["no_rows"]

    @pytest.mark.parametrize("bad", [0, 2001])
    def test_limit_must_respect_hard_max(self, bad: int) -> None:
        with pytest.raises(ValueError, match="max_rows"):
            DatasetLimits(max_rows=bad)


class TestRowRules:
    def test_row_shape(self) -> None:
        bad = RawRow(row_number=4, values={}, field_count=2)
        [issue] = RowShapeRule().check(bad, ctx())
        assert (issue.code, issue.row) == ("field_count", 4)
        assert RowShapeRule().check(row(), ctx()) == []

    def test_file_paths_json(self) -> None:
        [issue] = FilePathsJsonRule().check(row(7, files='{"a": 1}'), ctx())
        assert (issue.row, issue.column) == (7, "file_paths_json")
        assert issue.message == "Expected a JSON array of strings, got object."
        assert FilePathsJsonRule().check(row(files='["a.pdf"]'), ctx()) == []

    def test_variables_json(self) -> None:
        [issue] = VariablesJsonRule().check(row(3, variables='{"a": '), ctx())
        assert (issue.code, issue.row, issue.column) == ("invalid_variables", 3, "variables_json")
        assert issue.message.startswith("Invalid JSON at char")

    @pytest.mark.parametrize("expected", ["", "   ", "\n"])
    def test_expected_output_required(self, expected: str) -> None:
        [issue] = ExpectedOutputRule().check(row(12, expected=expected), ctx())
        assert issue.code == "empty_expected_output"
        assert issue.row == 12


class TestVariableResolution:
    def test_missing_from_either_layer(self) -> None:
        c = ctx(system="Role: {{role}}", user="Hi {{customer_name}}")
        [issue] = VariableResolutionRule().check(row(5, variables='{"role": "agent"}'), c)
        assert issue.code == "missing_variable"
        assert "{{customer_name}}" in issue.message
        assert (issue.row, issue.column) == (5, "variables_json")

    def test_null_value_counts_as_missing(self) -> None:
        issues = VariableResolutionRule().check(row(variables='{"a": null}'), ctx(user="{{a}}"))
        assert [i.code for i in issues] == ["missing_variable"]

    def test_all_defined(self) -> None:
        assert VariableResolutionRule().check(row(variables='{"a": 1}'), ctx(user="{{a}}")) == []

    def test_invalid_json_is_left_to_its_own_rule(self) -> None:
        assert VariableResolutionRule().check(row(variables="{"), ctx(user="{{a}}")) == []


class TestDatasetWarnings:
    def test_unused_variables_counted_across_rows(self) -> None:
        d = dataset(
            row(1, variables='{"a": 1, "ticket_id": 7}'),
            row(2, variables='{"a": 2, "ticket_id": 8}'),
            row(3, variables="not json"),
        )
        [issue] = UnusedVariablesRule().check(d, ctx(user="{{a}}"))
        assert issue.severity is Severity.WARNING
        assert (
            issue.message == "`ticket_id` is supplied in 2 row(s) but isn't used by the template."
        )
        assert "{{ticket_id}}" in issue.hint

    def test_mixed_format_names_text_rows(self) -> None:
        rows = [row(n, expected='{"ok": true}') for n in range(1, 10)] + [row(10, expected="oops")]
        [issue] = MixedFormatRule().check(dataset(*rows), ctx())
        assert issue.severity is Severity.WARNING
        assert issue.message == "90% of expected outputs are JSON. Rows 10 aren't."

    def test_mixed_format_quiet_when_mostly_text(self) -> None:
        d = dataset(row(1, expected="[1]"), row(2, expected="a"), row(3, expected="b"))
        assert MixedFormatRule().check(d, ctx()) == []

    def test_mixed_format_quiet_when_all_json(self) -> None:
        assert MixedFormatRule().check(dataset(row(1, expected="{}")), ctx()) == []
