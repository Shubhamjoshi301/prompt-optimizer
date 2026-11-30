import re

import pytest

from optimizer.domain.datasets.json_cells import (
    JsonCellError,
    loads_strict,
    parse_file_paths,
    parse_variables,
)


class TestLoadsStrict:
    def test_parses_normal_json(self) -> None:
        assert loads_strict('{"a": [1, 2.5, null, true]}') == {"a": [1, 2.5, None, True]}

    @pytest.mark.parametrize("text", ["NaN", "[Infinity]", '{"x": -Infinity}'])
    def test_rejects_non_finite_constants(self, text: str) -> None:
        with pytest.raises(JsonCellError, match="not allowed"):
            loads_strict(text)

    def test_rejects_duplicate_keys(self) -> None:
        with pytest.raises(JsonCellError, match="duplicate key 'a'"):
            loads_strict('{"a": 1, "a": 2}')

    def test_reports_position_without_quoting_content(self) -> None:
        with pytest.raises(JsonCellError) as info:
            loads_strict('{"secret": "oops}')
        assert "char" in info.value.reason
        assert "secret" not in info.value.reason


class TestFilePaths:
    @pytest.mark.parametrize("cell", ["", "   "])
    def test_empty_cell_means_no_files(self, cell: str) -> None:
        assert parse_file_paths(cell) == ()

    def test_array_of_paths_keeps_order(self) -> None:
        assert parse_file_paths('["b.pdf", "a.png"]') == ("b.pdf", "a.png")

    def test_empty_array(self) -> None:
        assert parse_file_paths("[]") == ()

    @pytest.mark.parametrize(
        ("cell", "reason"),
        [
            ('{"a": 1}', "got object"),
            ('"a.pdf"', "got string"),
            ("[1]", "item [0]"),
            ('["ok.pdf", ""]', "item [1]"),
            ("[", "invalid JSON"),
        ],
    )
    def test_rejects_wrong_shapes(self, cell: str, reason: str) -> None:
        with pytest.raises(JsonCellError, match=re.escape(reason)):
            parse_file_paths(cell)


class TestVariables:
    def test_empty_cell_means_no_variables(self) -> None:
        assert parse_variables("") == {}

    def test_object(self) -> None:
        assert parse_variables('{"name": "Acme", "n": 3}') == {"name": "Acme", "n": 3}

    @pytest.mark.parametrize(
        ("cell", "kind"), [("[1]", "array"), ("3", "number"), ("null", "null")]
    )
    def test_rejects_non_objects(self, cell: str, kind: str) -> None:
        with pytest.raises(JsonCellError, match=f"got {kind}"):
            parse_variables(cell)
