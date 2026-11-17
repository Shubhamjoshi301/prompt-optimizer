import hashlib

import pytest

from optimizer.domain.common.hashing import (
    HASH_HEX_LENGTH,
    is_hash,
    json_hash,
    length_prefixed_hash,
    sha256_hex,
)

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
ABC_SHA256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


class TestSha256Hex:
    @pytest.mark.parametrize(("data", "expected"), [(b"", EMPTY_SHA256), (b"abc", ABC_SHA256)])
    def test_known_vectors(self, data: bytes, expected: str) -> None:
        assert sha256_hex(data) == expected


class TestJsonHash:
    def test_hashes_the_canonical_encoding(self) -> None:
        assert json_hash({"b": 1, "a": 2}) == sha256_hex(b'{"a":2,"b":1}')

    def test_key_order_does_not_change_the_hash(self) -> None:
        assert json_hash({"x": 1, "y": 2}) == json_hash({"y": 2, "x": 1})

    def test_different_values_hash_differently(self) -> None:
        assert json_hash({"temperature": 0.0}) != json_hash({"temperature": 0.1})


class TestLengthPrefixedHash:
    def test_matches_the_documented_layout(self) -> None:
        # LLD-03: b"v1\0" + len(bytes).to_bytes(8, "big") + bytes, per part.
        system, user = "Be brief.", "Summarise {{doc}}"
        raw = b"v1\0"
        for part in (system, user):
            data = part.encode()
            raw += len(data).to_bytes(8, "big") + data
        assert length_prefixed_hash("v1", system, user) == hashlib.sha256(raw).hexdigest()

    def test_prefix_counts_bytes_not_characters(self) -> None:
        # "é" is 1 character but 2 UTF-8 bytes.
        expected = hashlib.sha256(b"v1\0" + (2).to_bytes(8, "big") + "é".encode()).hexdigest()
        assert length_prefixed_hash("v1", "é") == expected

    def test_moving_the_boundary_changes_the_hash(self) -> None:
        assert length_prefixed_hash("v1", "ab", "c") != length_prefixed_hash("v1", "a", "bc")

    def test_empty_parts_are_not_ignored(self) -> None:
        assert length_prefixed_hash("v1", "a", "") != length_prefixed_hash("v1", "", "a")
        assert length_prefixed_hash("v1", "a") != length_prefixed_hash("v1", "a", "")

    def test_version_is_part_of_the_hash(self) -> None:
        assert length_prefixed_hash("v1", "x") != length_prefixed_hash("v2", "x")

    @pytest.mark.parametrize("bad", ["", "v\0"])
    def test_rejects_bad_version(self, bad: str) -> None:
        with pytest.raises(ValueError, match="version"):
            length_prefixed_hash(bad, "x")


class TestIsHash:
    def test_accepts_output_of_this_module(self) -> None:
        assert is_hash(sha256_hex(b"x"))
        assert len(sha256_hex(b"x")) == HASH_HEX_LENGTH

    @pytest.mark.parametrize(
        "bad", ["", "abc", EMPTY_SHA256.upper(), EMPTY_SHA256 + "0", "g" * HASH_HEX_LENGTH]
    )
    def test_rejects_others(self, bad: str) -> None:
        assert not is_hash(bad)
