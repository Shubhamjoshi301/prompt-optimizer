"""CSV parsing (LLD-04 CsvDatasetParser, DS-03 encoding).

Turns raw bytes into a header and raw string rows. It only fails on problems
that make the file unreadable as a whole (encoding, CSV syntax, empty file);
everything else is a validation rule, so the user sees all issues at once.
"""

import csv
import io
from collections.abc import Mapping
from dataclasses import dataclass

from optimizer.domain.common.errors import ValidationFailed, ValidationIssue

FILE_PATHS = "file_paths_json"
VARIABLES = "variables_json"
EXPECTED = "expected_output"
CSV_COLUMNS = (FILE_PATHS, VARIABLES, EXPECTED)

_UTF8_BOM = b"\xef\xbb\xbf"


@dataclass(frozen=True, slots=True)
class RawRow:
    """One data record. ``row_number`` is 1-based and excludes the header (DB-04)."""

    row_number: int
    values: Mapping[str, str]
    field_count: int

    def get(self, column: str) -> str:
        return self.values.get(column, "")


@dataclass(frozen=True, slots=True)
class ParsedDataset:
    header: tuple[str, ...]
    rows: tuple[RawRow, ...]
    encoding: str  # "utf-8" or "utf-8-sig"


def parse_csv(data: bytes) -> ParsedDataset:
    """Decode and split the CSV. Fully empty records (blank lines) are skipped."""
    encoding = "utf-8-sig" if data.startswith(_UTF8_BOM) else "utf-8"
    try:
        text = data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise _fail(
            "encoding",
            f"The file isn't valid UTF-8 (byte {exc.start}).",
            "Save the CSV as UTF-8, with or without BOM.",
        ) from exc

    if not text.strip():
        raise _fail("empty_file", "The file is empty.", "Add a header row and at least one row.")

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = tuple(next(reader))
        rows: list[RawRow] = []
        for record in reader:
            if not record or all(field == "" for field in record):
                continue
            values = dict(zip(header, record, strict=False))
            rows.append(RawRow(row_number=len(rows) + 1, values=values, field_count=len(record)))
    except csv.Error as exc:
        raise _fail(
            "csv_syntax",
            f"CSV syntax error on line {reader.line_num}: {exc}.",
            "Check quoting: a field containing commas, quotes or line breaks must be in "
            'double quotes, with inner quotes doubled ("").',
        ) from exc

    return ParsedDataset(header=header, rows=tuple(rows), encoding=encoding)


def _fail(code: str, message: str, hint: str) -> ValidationFailed:
    return ValidationFailed([ValidationIssue(code=code, message=message, hint=hint)])
