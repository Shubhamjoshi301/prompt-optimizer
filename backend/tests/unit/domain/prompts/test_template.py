import pytest

from optimizer.domain.prompts.template import (
    Literal,
    TemplateSyntaxError,
    Variable,
    parse_template,
)


class TestParsing:
    def test_plain_text_is_one_literal(self) -> None:
        assert parse_template("Hello").segments == (Literal("Hello"),)

    def test_empty_template(self) -> None:
        parsed = parse_template("")
        assert parsed.segments == ()
        assert parsed.variables == frozenset()

    def test_variable_between_literals(self) -> None:
        assert parse_template("Hi {{name}}!").segments == (
            Literal("Hi "),
            Variable(name="name", offset=3),
            Literal("!"),
        )

    def test_adjacent_variables(self) -> None:
        segments = parse_template("{{a}}{{b}}").segments
        assert segments == (Variable("a", 0), Variable("b", 5))

    @pytest.mark.parametrize("text", ["{{ name }}", "{{name }}", "{{\tname\t}}", "{{  name}}"])
    def test_spaces_and_tabs_inside_braces(self, text: str) -> None:
        assert parse_template(text).variables == {"name"}

    def test_variables_are_deduplicated(self) -> None:
        assert parse_template("{{x}} and {{y}} and {{x}}").variables == {"x", "y"}

    @pytest.mark.parametrize("name", ["_", "a1", "A_b_2", "_private"])
    def test_valid_names(self, name: str) -> None:
        assert parse_template("{{" + name + "}}").variables == {name}

    def test_text_is_kept_byte_exact(self) -> None:
        text = "  line one\r\n\tline two  \n"
        parsed = parse_template(text)
        assert parsed.text == text
        assert parsed.segments == (Literal(text),)


class TestEscapingAndLoneBraces:
    def test_escape_gives_literal_braces(self) -> None:
        assert parse_template(r"use \{{name}} literally").segments == (
            Literal("use {{name}} literally"),
        )

    def test_escape_next_to_variable(self) -> None:
        parsed = parse_template(r"\{{{{x}}")
        assert parsed.segments == (Literal("{{"), Variable("x", 3))

    @pytest.mark.parametrize("text", ["{", "}", "}}", "a { b } c", '{"json": 1}', "x}}y"])
    def test_lone_braces_are_literal(self, text: str) -> None:
        assert parse_template(text).segments == (Literal(text),)

    def test_json_example_around_a_variable(self) -> None:
        assert parse_template('{"total": {{total}}}').variables == {"total"}


class TestSyntaxErrors:
    @pytest.mark.parametrize(
        ("text", "offset", "reason"),
        [
            ("{{}}", 0, "variable name"),
            ("{{ }}", 0, "variable name"),
            ("ab {{1x}}", 3, "variable name"),
            ("{{name", 0, "'}}'"),
            ("{{name}", 0, "'}}'"),
            ("{{first name}}", 0, "'}}'"),
            ("{{na-me}}", 0, "'}}'"),
            ("ok {{a}} then {{", 14, "variable name"),
            ("{{\nname}}", 0, "variable name"),
        ],
    )
    def test_reports_offset_and_reason(self, text: str, offset: int, reason: str) -> None:
        with pytest.raises(TemplateSyntaxError) as info:
            parse_template(text)
        assert info.value.offset == offset
        assert reason in info.value.reason

    def test_message_does_not_contain_template_text(self) -> None:
        with pytest.raises(TemplateSyntaxError) as info:
            parse_template("SECRET {{")
        assert "SECRET" not in str(info.value)

    def test_is_a_domain_error_with_code(self) -> None:
        with pytest.raises(TemplateSyntaxError) as info:
            parse_template("{{")
        assert info.value.code == "template_syntax"
