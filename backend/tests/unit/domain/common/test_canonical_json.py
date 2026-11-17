import math

import pytest

from optimizer.domain.common.canonical_json import CanonicalJsonError, canonical_json


class TestEncoding:
    def test_keys_are_sorted_and_whitespace_removed(self) -> None:
        assert canonical_json({"b": 1, "a": [1, 2]}) == b'{"a":[1,2],"b":1}'

    def test_insertion_order_does_not_matter(self) -> None:
        assert canonical_json({"x": 1, "y": {"q": 2, "p": 3}}) == canonical_json(
            {"y": {"p": 3, "q": 2}, "x": 1}
        )

    def test_nested_keys_are_sorted(self) -> None:
        assert canonical_json({"o": {"z": None, "a": True}}) == b'{"o":{"a":true,"z":null}}'

    def test_non_ascii_is_kept_as_utf8(self) -> None:
        assert canonical_json({"name": "café"}) == '{"name":"café"}'.encode()

    def test_list_order_is_preserved(self) -> None:
        assert canonical_json([3, 1, 2]) == b"[3,1,2]"

    def test_bool_and_int_encode_differently(self) -> None:
        assert canonical_json(True) != canonical_json(1)

    @pytest.mark.parametrize(
        ("value", "expected"),
        [(None, b"null"), ("s", b'"s"'), (0.5, b"0.5"), (-3, b"-3"), ({}, b"{}"), ([], b"[]")],
    )
    def test_scalars_and_empties(self, value: object, expected: bytes) -> None:
        assert canonical_json(value) == expected  # type: ignore[arg-type]


class TestRejection:
    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
    def test_non_finite_numbers(self, bad: float) -> None:
        with pytest.raises(CanonicalJsonError, match="not a finite number"):
            canonical_json({"p": bad})

    def test_non_string_key(self) -> None:
        with pytest.raises(CanonicalJsonError, match="key 1 is not a string"):
            canonical_json({1: "a"})  # type: ignore[dict-item]

    @pytest.mark.parametrize("bad", [(1, 2), {1, 2}, b"x", object()])
    def test_non_json_types(self, bad: object) -> None:
        with pytest.raises(CanonicalJsonError, match="is not a JSON type"):
            canonical_json(bad)  # type: ignore[arg-type]

    def test_error_names_the_path(self) -> None:
        with pytest.raises(CanonicalJsonError, match=r"\$\.params\.top_p"):
            canonical_json({"params": {"top_p": math.nan}})

    def test_error_path_includes_list_index(self) -> None:
        with pytest.raises(CanonicalJsonError, match=r"\$\.items\[1\]"):
            canonical_json({"items": [1, math.inf]})
