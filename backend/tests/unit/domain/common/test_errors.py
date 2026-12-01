import pytest

from optimizer.domain.common.errors import (
    AppError,
    BudgetExhausted,
    CaseError,
    Conflict,
    DomainError,
    IllegalTransition,
    LimitExceeded,
    NotFound,
    ProviderError,
    Severity,
    StaleRevision,
    ValidationFailed,
    ValidationIssue,
)

ALL_ERRORS: list[type[AppError]] = [
    AppError,
    DomainError,
    ValidationFailed,
    NotFound,
    Conflict,
    IllegalTransition,
    StaleRevision,
    LimitExceeded,
    BudgetExhausted,
    ProviderError,
    CaseError,
]


class TestHierarchy:
    @pytest.mark.parametrize(
        ("cls", "parent"),
        [
            (DomainError, AppError),
            (ProviderError, AppError),
            (CaseError, AppError),
            (ValidationFailed, DomainError),
            (NotFound, DomainError),
            (Conflict, DomainError),
            (IllegalTransition, Conflict),
            (StaleRevision, Conflict),
            (LimitExceeded, DomainError),
            (BudgetExhausted, DomainError),
        ],
    )
    def test_matches_lld_22(self, cls: type[AppError], parent: type[AppError]) -> None:
        assert issubclass(cls, parent)

    def test_execution_errors_are_not_domain_errors(self) -> None:
        assert not issubclass(ProviderError, DomainError)
        assert not issubclass(CaseError, DomainError)

    def test_codes_are_unique(self) -> None:
        codes = [cls.code for cls in ALL_ERRORS]
        assert len(codes) == len(set(codes))


class TestFields:
    def test_validation_failed_keeps_issues(self) -> None:
        issue = ValidationIssue(
            code="bad_json",
            message="Invalid JSON",
            hint="Fix the JSON",
            row=9,
            column="variables_json",
        )
        err = ValidationFailed([issue])
        assert err.issues == (issue,)
        assert err.message == "1 validation issue(s)"

    def test_issue_severity_defaults_to_blocking_error(self) -> None:
        issue = ValidationIssue(code="c", message="m", hint="h")
        assert issue.severity is Severity.ERROR
        assert issue.is_blocking
        assert not ValidationIssue("c", "m", "h", severity=Severity.WARNING).is_blocking

    def test_validation_failed_needs_an_issue(self) -> None:
        with pytest.raises(ValueError, match="at least one"):
            ValidationFailed([])

    def test_illegal_transition(self) -> None:
        err = IllegalTransition("run", "cancelled", "running")
        assert (err.from_state, err.to_state) == ("cancelled", "running")
        assert str(err) == "run can't go from cancelled to running"

    def test_limit_exceeded(self) -> None:
        err = LimitExceeded("run.repeats", 7, 5)
        assert str(err) == "run.repeats = 7 exceeds the maximum of 5"

    def test_provider_error(self) -> None:
        err = ProviderError(
            "rate limited", error_class="rate_limited", retryable=True, http_status=429
        )
        assert err.retryable
        assert err.http_status == 429

    def test_case_error(self) -> None:
        assert CaseError("file_changed", "sha256 mismatch").reason == "file_changed"

    def test_not_found(self) -> None:
        assert str(NotFound("experiment", "abc")) == "experiment abc not found"
