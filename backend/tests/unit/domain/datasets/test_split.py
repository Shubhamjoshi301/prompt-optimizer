import uuid

import pytest

from optimizer.domain.common.errors import Severity
from optimizer.domain.common.hashing import sha256_hex
from optimizer.domain.common.ids import CaseId, DatasetVersionId, case_id_for
from optimizer.domain.datasets.split import (
    Partition,
    assign_split,
    default_holdout,
    split_bucket,
)

DV = DatasetVersionId(uuid.UUID("0190a0b0-0000-7000-8000-0000000000d2"))
CASES = [case_id_for(DV, n) for n in range(1, 1001)]


class TestBucket:
    def test_matches_the_lld_04_formula(self) -> None:
        case = CASES[0]
        expected = int(sha256_hex(f"s1:{case}".encode())[:8], 16) % 100
        assert split_bucket("s1", case) == expected

    def test_is_in_range(self) -> None:
        assert all(0 <= split_bucket("s", c) < 100 for c in CASES)


class TestAssignSplit:
    def test_is_deterministic_and_order_independent(self) -> None:
        a = assign_split(CASES, "seed", 30)
        b = assign_split(list(reversed(CASES)), "seed", 30)
        assert a == b

    def test_share_is_close_to_holdout_pct(self) -> None:
        holdout = sum(p is Partition.HOLDOUT for p in assign_split(CASES, "seed", 30).values())
        assert 250 <= holdout <= 350

    def test_zero_pct_means_no_holdout(self) -> None:
        assert set(assign_split(CASES, "seed", 0).values()) == {Partition.OPTIMIZATION}

    def test_seed_changes_the_split(self) -> None:
        assert assign_split(CASES, "a", 30) != assign_split(CASES, "b", 30)

    def test_raising_pct_only_moves_cases_into_holdout(self) -> None:
        low, high = assign_split(CASES, "s", 20), assign_split(CASES, "s", 40)
        assert all(high[c] is Partition.HOLDOUT for c in CASES if low[c] is Partition.HOLDOUT)

    @pytest.mark.parametrize("pct", [-1, 51])
    def test_rejects_out_of_range_pct(self, pct: int) -> None:
        with pytest.raises(ValueError, match="holdout_pct"):
            assign_split(CASES, "s", pct)

    def test_rejects_empty_seed(self) -> None:
        with pytest.raises(ValueError, match="seed"):
            assign_split(CASES, "", 30)

    def test_empty_input(self) -> None:
        assert assign_split(list[CaseId](), "s", 30) == {}


class TestDefaultHoldout:
    def test_thirty_or_more_cases(self) -> None:
        assert default_holdout(30) == (30, None)

    def test_fewer_cases_warns(self) -> None:
        pct, warning = default_holdout(29)
        assert pct == 0
        assert warning is not None
        assert warning.severity is Severity.WARNING
        assert warning.code == "no_holdout"
