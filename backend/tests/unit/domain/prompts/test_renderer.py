import math

import pytest

from optimizer.domain.common.canonical_json import CanonicalJsonError
from optimizer.domain.prompts.renderer import (
    MissingVariableError,
    check_variables,
    render,
    render_value,
)
from optimizer.domain.prompts.template import parse_template


class TestRenderValue:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("  keep spaces \n", "  keep spaces \n"),
            ("", ""),
            (3, "3"),
            (0.5, "0.5"),
            (True, "true"),
            (False, "false"),
            ({"b": 1, "a": "é"}, '{"a":"é","b":1}'),
            ([1, "x", None], '[1,"x",null]'),
        ],
    )
    def test_rules_from_lld_03(self, value: object, expected: str) -> None:
        assert render_value(value) == expected  # type: ignore[arg-type]

    def test_non_finite_number_is_rejected(self) -> None:
        with pytest.raises(CanonicalJsonError):
            render_value(math.nan)


class TestRender:
    def test_substitutes_values(self) -> None:
        t = parse_template("Vendor: {{vendor}}, total {{total}}")
        assert render(t, {"vendor": "Acme", "total": 120.5}) == "Vendor: Acme, total 120.5"

    def test_same_variable_twice(self) -> None:
        assert render(parse_template("{{x}}-{{x}}"), {"x": "a"}) == "a-a"

    def test_escape_renders_literal_braces(self) -> None:
        assert render(parse_template(r"\{{x}} = {{x}}"), {"x": 1}) == "{{x}} = 1"

    def test_is_deterministic_for_objects(self) -> None:
        t = parse_template("{{o}}")
        assert render(t, {"o": {"y": 2, "x": 1}}) == render(t, {"o": {"x": 1, "y": 2}})

    def test_extra_values_are_ignored(self) -> None:
        assert render(parse_template("{{a}}"), {"a": "1", "unused": "2"}) == "1"

    def test_template_without_variables(self) -> None:
        assert render(parse_template("static"), {}) == "static"

    def test_empty_string_value_is_allowed(self) -> None:
        assert render(parse_template("[{{a}}]"), {"a": ""}) == "[]"

    def test_rendered_value_is_not_parsed_again(self) -> None:
        assert render(parse_template("{{a}}"), {"a": "{{b}}"}) == "{{b}}"


class TestMissing:
    def test_absent_variable(self) -> None:
        with pytest.raises(MissingVariableError) as info:
            render(parse_template("{{a}}"), {})
        assert info.value.names == ("a",)

    def test_null_counts_as_missing(self) -> None:
        with pytest.raises(MissingVariableError):
            render(parse_template("{{a}}"), {"a": None})

    def test_reports_all_missing_sorted(self) -> None:
        with pytest.raises(MissingVariableError) as info:
            render(parse_template("{{c}} {{a}} {{b}}"), {"b": "ok"})
        assert info.value.names == ("a", "c")
        assert info.value.code == "missing_variable"


class TestCheckVariables:
    def test_missing_and_unused(self) -> None:
        check = check_variables(frozenset({"a", "b"}), {"b": 1, "c": 2})
        assert check.missing == {"a"}
        assert check.unused == {"c"}
        assert not check.ok

    def test_null_value_is_missing_not_unused(self) -> None:
        check = check_variables(frozenset({"a"}), {"a": None})
        assert check.missing == {"a"}
        assert check.unused == frozenset()

    def test_all_good(self) -> None:
        check = check_variables(frozenset({"a"}), {"a": "x"})
        assert check.ok
        assert check.unused == frozenset()
