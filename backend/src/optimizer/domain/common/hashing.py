"""Content hashing for immutable snapshots (PAT-12, DB-12).

Design: docs/design/03-low-level-design.md#lld-18-context-hashing and the prompt
content hash in LLD-03. All hashes are lowercase hex SHA-256 (64 chars).
"""

import hashlib

from optimizer.domain.common.canonical_json import JsonValue, canonical_json

HASH_HEX_LENGTH = 64
_LENGTH_PREFIX_BYTES = 8


def sha256_hex(data: bytes) -> str:
    """SHA-256 of raw bytes, as lowercase hex. Used for file bytes and CSVs."""
    return hashlib.sha256(data).hexdigest()


def json_hash(value: JsonValue) -> str:
    """SHA-256 of the canonical JSON encoding. Used for configs and contexts."""
    return sha256_hex(canonical_json(value))


def length_prefixed_hash(version: str, *parts: str) -> str:
    """SHA-256 over versioned, length-prefixed UTF-8 parts. Used for prompt text.

    Layout: ``version + NUL`` then, per part, its UTF-8 byte length as an
    8-byte big-endian integer, then the bytes. The prefix uses the *byte*
    length, so ("ab", "c") and ("a", "bc") can never collide.
    """
    if not version or "\0" in version:
        raise ValueError("version must be non-empty and contain no NUL")
    digest = hashlib.sha256()
    digest.update(version.encode("utf-8") + b"\0")
    for part in parts:
        data = part.encode("utf-8")
        digest.update(len(data).to_bytes(_LENGTH_PREFIX_BYTES, "big"))
        digest.update(data)
    return digest.hexdigest()


def is_hash(value: str) -> bool:
    """True if ``value`` looks like a hash this module produced."""
    return len(value) == HASH_HEX_LENGTH and all(c in "0123456789abcdef" for c in value)
