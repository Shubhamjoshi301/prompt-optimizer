from optimizer.domain.datasets.csv_parser import ParsedDataset
from optimizer.domain.datasets.rules import ValidationContext
from optimizer.domain.datasets.validator import ValidationReport, validate_csv
from optimizer.domain.prompts.template import parse_template

HEADER = "file_paths_json,variables_json,expected_output\n"


def ctx(user: str = "Summarise {{doc}}") -> ValidationContext:
    return ValidationContext(system=parse_template("Be brief."), user=parse_template(user))


def run(
    csv_text: str, user: str = "Summarise {{doc}}"
) -> tuple[ParsedDataset | None, ValidationReport]:
    return validate_csv(csv_text.encode(), ctx(user))


class TestEndToEnd:
    def test_valid_dataset_is_runnable(self) -> None:
        text = (
            HEADER
            + '"[""a.pdf""]","{""doc"": ""x""}","{""total"": 1}"\n,"{""doc"": ""y""}",plain\n'
        )
        parsed, report = run(text)
        assert parsed is not None
        assert report.is_runnable
        assert report.errors == ()
        summary = report.format_summary
        assert summary is not None
        assert (summary.row_count, summary.json_count) == (2, 1)
        assert summary.json_share == 0.5
        assert summary.variable_names == ("doc",)

    def test_collects_issues_from_many_rows_sorted_by_row(self) -> None:
        text = HEADER + ',"{""doc"": 1}",\n"{}",,ok\n,"{""doc"": 1}",ok\n'
        _, report = run(text)
        assert not report.is_runnable
        assert [(i.row, i.code) for i in report.errors] == [
            (1, "empty_expected_output"),
            (2, "invalid_file_paths"),
            (2, "missing_variable"),
        ]

    def test_warnings_do_not_block(self) -> None:
        text = HEADER + ',"{""doc"": 1, ""extra"": 2}",ok\n'
        _, report = run(text)
        assert report.is_runnable
        assert [i.code for i in report.warnings] == ["unused_variable"]

    def test_broken_header_skips_row_rules(self) -> None:
        text = "file_paths_json,expected_output,notes\n,,\n,,\n"
        parsed, report = run(text)
        assert parsed is not None
        assert {i.code for i in report.issues} == {"unknown_column", "missing_column"}
        assert report.format_summary is None

    def test_unreadable_file_gives_a_report_not_an_exception(self) -> None:
        parsed, report = validate_csv(b"\xff\xfe\x00", ctx())
        assert parsed is None
        assert [i.code for i in report.errors] == ["encoding"]

    def test_issue_messages_never_quote_cell_content(self) -> None:
        marker = "TOP-SECRET-VALUE"
        text = HEADER + f'"{marker}","{{""doc"": ""{marker}""",\n'
        _, report = run(text)
        assert report.issues
        for issue in report.issues:
            assert marker not in issue.message
            assert marker not in issue.hint
