"""Optimization/holdout split (DS-09, Q8, LLD-04 SplitAssigner, DB-04).

bucket = int(sha256(f"{seed}:{case_id}")[:8], 16) % 100; holdout if bucket < holdout_pct.
Deterministic, independent of row order, and stable across re-validation.
"""

from collections.abc import Iterable
from enum import StrEnum

from optimizer.domain.common.errors import Severity, ValidationIssue
from optimizer.domain.common.hashing import sha256_hex
from optimizer.domain.common.ids import CaseId

DEFAULT_HOLDOUT_PCT = 30
MIN_CASES_FOR_HOLDOUT = 30
MAX_HOLDOUT_PCT = 50


class Partition(StrEnum):
    ALL = "all"
    OPTIMIZATION = "optimization"
    HOLDOUT = "holdout"


def split_bucket(seed: str, case_id: CaseId) -> int:
    return int(sha256_hex(f"{seed}:{case_id}".encode())[:8], 16) % 100


def assign_split(
    case_ids: Iterable[CaseId], seed: str, holdout_pct: int
) -> dict[CaseId, Partition]:
    if not seed:
        raise ValueError("seed must be non-empty")
    if not 0 <= holdout_pct <= MAX_HOLDOUT_PCT:
        raise ValueError(f"holdout_pct must be between 0 and {MAX_HOLDOUT_PCT}")
    return {
        case_id: (
            Partition.HOLDOUT
            if split_bucket(seed, case_id) < holdout_pct
            else Partition.OPTIMIZATION
        )
        for case_id in case_ids
    }


def default_holdout(case_count: int) -> tuple[int, ValidationIssue | None]:
    """Q8: 30% holdout with at least 30 cases, otherwise none, with a warning."""
    if case_count >= MIN_CASES_FOR_HOLDOUT:
        return DEFAULT_HOLDOUT_PCT, None
    return 0, ValidationIssue(
        code="no_holdout",
        message=(
            f"Only {case_count} case(s): no holdout split, so improvements can't be checked "
            "on unseen cases."
        ),
        hint=f"Add cases to reach at least {MIN_CASES_FOR_HOLDOUT} for a holdout split.",
        severity=Severity.WARNING,
    )
