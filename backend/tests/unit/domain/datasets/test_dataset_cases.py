import uuid

import pytest

from optimizer.domain.common.ids import DatasetVersionId, case_id_for
from optimizer.domain.datasets.cases import ExpectedOutput, OutputFormat, build_cases
from optimizer.domain.datasets.csv_parser import parse_csv

DV = DatasetVersionId(uuid.UUID("0190a0b0-0000-7000-8000-0000000000d1"))


class TestExpectedOutput:
    @pytest.mark.parametrize("raw", ['{"a": 1}', "[1, 2]", "  {}  "])
    def test_objects_and_arrays_are_json(self, raw: str) -> None:
        out = ExpectedOutput.from_raw(raw)
        assert out.format is OutputFormat.JSON
        assert out.raw == raw

    @pytest.mark.parametrize("raw", ["42", '"quoted"', "true", "null", "plain text", "{oops"])
    def test_scalars_and_non_json_are_text(self, raw: str) -> None:
        out = ExpectedOutput.from_raw(raw)
        assert out.format is OutputFormat.TEXT
        assert out.parsed_json is None


class TestBuildCases:
    def test_builds_cases_with_deterministic_ids(self) -> None:
        text = (
            "file_paths_json,variables_json,expected_output\n"
            '"[""a.pdf"", ""b.png""]","{""doc"": ""x""}","{""t"": 1}"\n'
            ",,plain\n"
        )
        first, second = build_cases(DV, parse_csv(text.encode()))
        assert first.id == case_id_for(DV, 1)
        assert first.file_paths == ("a.pdf", "b.png")
        assert first.variables == {"doc": "x"}
        assert first.expected.parsed_json == {"t": 1}
        assert second.row_number == 2
        assert second.file_paths == ()
        assert second.variables == {}
        assert second.expected.format is OutputFormat.TEXT
