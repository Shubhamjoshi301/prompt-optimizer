import uuid

import pytest

from optimizer.domain.common.ids import (
    DatasetVersionId,
    case_id_for,
    new_uuid7,
    uuid7_from,
)

ZERO_RANDOM = bytes(10)
FULL_RANDOM = b"\xff" * 10


class TestUuid7From:
    def test_version_and_variant(self) -> None:
        u = uuid7_from(1_700_000_000_000, FULL_RANDOM)
        assert u.version == 7
        assert u.variant == uuid.RFC_4122

    def test_timestamp_is_the_top_48_bits(self) -> None:
        ms = 1_700_000_000_123
        assert uuid7_from(ms, ZERO_RANDOM).int >> 80 == ms

    def test_exact_layout_with_zero_random(self) -> None:
        # ms=1 -> 000000000001, ver 7, rand_a 000, variant 8, rand_b 0
        assert str(uuid7_from(1, ZERO_RANDOM)) == "00000000-0001-7000-8000-000000000000"

    def test_is_deterministic(self) -> None:
        assert uuid7_from(42, FULL_RANDOM) == uuid7_from(42, FULL_RANDOM)

    def test_later_timestamp_sorts_later(self) -> None:
        assert uuid7_from(1000, FULL_RANDOM) < uuid7_from(1001, ZERO_RANDOM)

    @pytest.mark.parametrize("ms", [-1, 1 << 48])
    def test_rejects_out_of_range_timestamp(self, ms: int) -> None:
        with pytest.raises(ValueError, match="48 bits"):
            uuid7_from(ms, ZERO_RANDOM)

    @pytest.mark.parametrize("size", [0, 9, 11])
    def test_rejects_wrong_random_length(self, size: int) -> None:
        with pytest.raises(ValueError, match="10 bytes"):
            uuid7_from(1, bytes(size))


class TestNewUuid7:
    def test_is_version_7_and_unique(self) -> None:
        ids = {new_uuid7() for _ in range(1000)}
        assert len(ids) == 1000
        assert all(u.version == 7 for u in ids)


class TestCaseId:
    DV = DatasetVersionId(uuid.UUID("0190a0b0-0000-7000-8000-000000000001"))

    def test_is_deterministic(self) -> None:
        assert case_id_for(self.DV, 3) == case_id_for(self.DV, 3)

    def test_is_uuid5_of_row_number(self) -> None:
        assert case_id_for(self.DV, 3) == uuid.uuid5(self.DV, "3")

    def test_differs_by_row_and_by_dataset_version(self) -> None:
        other = DatasetVersionId(uuid.UUID("0190a0b0-0000-7000-8000-000000000002"))
        assert case_id_for(self.DV, 1) != case_id_for(self.DV, 2)
        assert case_id_for(self.DV, 1) != case_id_for(other, 1)

    @pytest.mark.parametrize("row", [0, -1])
    def test_rejects_non_positive_rows(self, row: int) -> None:
        with pytest.raises(ValueError, match="1-based"):
            case_id_for(self.DV, row)
