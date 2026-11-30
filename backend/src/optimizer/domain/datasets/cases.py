"""Dataset cases built from a valid dataset (LLD-02, DB-04, DS-02).

File references are kept as relative paths here. Resolving them to sniffed,
hashed ``FileRef`` values needs the storage port (LLD-05, next step).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from optimizer.domain.common.canonical_json import JsonValue
from optimizer.domain.common.ids import CaseId, DatasetVersionId, case_id_for
from optimizer.domain.datasets.csv_parser import (
    EXPECTED,
    FILE_PATHS,
    VARIABLES,
    ParsedDataset,
    RawRow,
)
from optimizer.domain.datasets.json_cells import (
    JsonCellError,
    loads_strict,
    parse_file_paths,
    parse_variables,
)


class OutputFormat(StrEnum):
    JSON = "json"
    TEXT = "text"


@dataclass(frozen=True, slots=True)
class ExpectedOutput:
    """The golden result, byte-exact. JSON format means it parses to an object or array."""

    raw: str
    format: OutputFormat
    parsed_json: JsonValue

    @classmethod
    def from_raw(cls, raw: str) -> Self:
        try:
            value = loads_strict(raw)
        except JsonCellError:
            return cls(raw=raw, format=OutputFormat.TEXT, parsed_json=None)
        if isinstance(value, dict | list):
            return cls(raw=raw, format=OutputFormat.JSON, parsed_json=value)
        return cls(raw=raw, format=OutputFormat.TEXT, parsed_json=None)


@dataclass(frozen=True, slots=True)
class DatasetCase:
    id: CaseId
    dataset_version_id: DatasetVersionId
    row_number: int
    variables: Mapping[str, JsonValue]
    expected: ExpectedOutput
    file_paths: tuple[str, ...]


def case_from_row(dataset_version_id: DatasetVersionId, row: RawRow) -> DatasetCase:
    """Build one case. The row must already have passed validation."""
    return DatasetCase(
        id=case_id_for(dataset_version_id, row.row_number),
        dataset_version_id=dataset_version_id,
        row_number=row.row_number,
        variables=parse_variables(row.get(VARIABLES)),
        expected=ExpectedOutput.from_raw(row.get(EXPECTED)),
        file_paths=parse_file_paths(row.get(FILE_PATHS)),
    )


def build_cases(
    dataset_version_id: DatasetVersionId, parsed: ParsedDataset
) -> tuple[DatasetCase, ...]:
    return tuple(case_from_row(dataset_version_id, row) for row in parsed.rows)
