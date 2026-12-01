"""Error hierarchy (LLD-22).

Every error carries a stable machine ``code`` and a human ``message``. Messages
must never contain prompt text, file contents or model output: context is carried
by IDs, row numbers, column names and JSON paths (NFR-09, CLAUDE.md).
The API maps DomainError subclasses to HTTP status codes; the worker maps them
to job and case outcomes.
"""

from dataclasses import dataclass
from enum import StrEnum


class AppError(Exception):
    """Base for every error this application raises on purpose."""

    code: str = "app_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


# ---------- Domain errors: a rule was broken (API 4xx) ----------


class DomainError(AppError):
    code = "domain_error"


class Severity(StrEnum):
    ERROR = "error"  # blocks runs (DS-04)
    WARNING = "warning"  # shown, never blocks


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    """One problem with user input, precise enough to fix (DS-04, LLD-04).

    ``message`` says what is wrong and ``hint`` how to fix it. Neither may quote
    dataset content: refer to rows, columns, JSON paths and variable names only.
    """

    code: str
    message: str
    hint: str
    severity: Severity = Severity.ERROR
    row: int | None = None
    column: str | None = None
    path: str | None = None

    @property
    def is_blocking(self) -> bool:
        return self.severity is Severity.ERROR


class ValidationFailed(DomainError):
    code = "validation_failed"

    def __init__(self, issues: list[ValidationIssue]) -> None:
        if not issues:
            raise ValueError("ValidationFailed needs at least one issue")
        super().__init__(f"{len(issues)} validation issue(s)")
        self.issues = tuple(issues)


class NotFound(DomainError):
    code = "not_found"

    def __init__(self, entity: str, entity_id: object) -> None:
        super().__init__(f"{entity} {entity_id} not found")
        self.entity = entity
        self.entity_id = entity_id


class Conflict(DomainError):
    code = "conflict"


class IllegalTransition(Conflict):
    code = "illegal_transition"

    def __init__(self, entity: str, from_state: str, to_state: str) -> None:
        super().__init__(f"{entity} can't go from {from_state} to {to_state}")
        self.entity = entity
        self.from_state = from_state
        self.to_state = to_state


class StaleRevision(Conflict):
    code = "stale_revision"

    def __init__(self, entity: str, expected: int, actual: int) -> None:
        super().__init__(f"{entity} revision is {actual}, expected {expected}")
        self.entity = entity
        self.expected = expected
        self.actual = actual


class LimitExceeded(DomainError):
    code = "limit_exceeded"

    def __init__(self, limit: str, requested: float, maximum: float) -> None:
        super().__init__(f"{limit} = {requested:g} exceeds the maximum of {maximum:g}")
        self.limit = limit
        self.requested = requested
        self.maximum = maximum


class BudgetExhausted(DomainError):
    code = "budget_exhausted"


# ---------- Execution errors: something failed while running (worker) ----------


class ProviderError(AppError):
    """A model call failed. Adapters translate SDK errors into this."""

    code = "provider_error"

    def __init__(
        self, message: str, *, error_class: str, retryable: bool, http_status: int | None = None
    ) -> None:
        super().__init__(message)
        self.error_class = error_class
        self.retryable = retryable
        self.http_status = http_status


class CaseError(AppError):
    """One case can't run, e.g. file_changed, file_unavailable, render_error."""

    code = "case_error"

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
