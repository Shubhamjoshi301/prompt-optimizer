import pytest

from optimizer.domain.common.errors import ValidationFailed
from optimizer.domain.datasets.csv_parser import CSV_COLUMNS, parse_csv

HEADER = "file_paths_json,variables_json,expected_output\r\n"


def codes(exc: ValidationFailed) -> list[str]:
    return [i.code for i in exc.issues]


class TestDecoding:
    def test_plain_utf8(self) -> None:
        parsed = parse_csv((HEADER + ',,"ok"\r\n').encode())
        assert parsed.encoding == "utf-8"
        assert parsed.header == CSV_COLUMNS

    def test_utf8_with_bom_strips_the_bom_from_the_header(self) -> None:
        parsed = parse_csv(b"\xef\xbb\xbf" + (HEADER + ",,x\r\n").encode())
        assert parsed.encoding == "utf-8-sig"
        assert parsed.header[0] == "file_paths_json"

    def test_non_utf8_is_rejected_with_byte_offset(self) -> None:
        data = HEADER.encode() + b",,caf\xe9\r\n"  # Latin-1 'é'
        with pytest.raises(ValidationFailed) as info:
            parse_csv(data)
        assert codes(info.value) == ["encoding"]
        assert "byte" in info.value.issues[0].message

    @pytest.mark.parametrize("data", [b"", b"  \r\n"])
    def test_empty_file(self, data: bytes) -> None:
        with pytest.raises(ValidationFailed) as info:
            parse_csv(data)
        assert codes(info.value) == ["empty_file"]


class TestRows:
    def test_row_numbers_are_1_based_and_skip_blank_lines(self) -> None:
        parsed = parse_csv((HEADER + ",,a\r\n\r\n,,b\r\n").encode())
        assert [r.row_number for r in parsed.rows] == [1, 2]
        assert [r.get("expected_output") for r in parsed.rows] == ["a", "b"]

    def test_quoted_fields_keep_commas_quotes_and_newlines(self) -> None:
        cell = '"line 1, with comma\nline ""2"""'
        parsed = parse_csv((HEADER + f",,{cell}\r\n").encode())
        assert parsed.rows[0].get("expected_output") == 'line 1, with comma\nline "2"'

    def test_values_are_byte_exact(self) -> None:
        parsed = parse_csv((HEADER + ',,"  padded  "\r\n').encode())
        assert parsed.rows[0].get("expected_output") == "  padded  "

    def test_field_count_is_recorded(self) -> None:
        parsed = parse_csv((HEADER + ",x\r\n,,a,extra\r\n").encode())
        assert [r.field_count for r in parsed.rows] == [2, 4]

    def test_missing_trailing_field_reads_as_empty(self) -> None:
        parsed = parse_csv((HEADER + ",x\r\n").encode())
        assert parsed.rows[0].get("expected_output") == ""

    def test_header_only(self) -> None:
        assert parse_csv(HEADER.encode()).rows == ()

    def test_unterminated_quote_is_a_syntax_error(self) -> None:
        with pytest.raises(ValidationFailed) as info:
            parse_csv((HEADER + ',,"never closed\r\n').encode())
        assert codes(info.value) == ["csv_syntax"]
