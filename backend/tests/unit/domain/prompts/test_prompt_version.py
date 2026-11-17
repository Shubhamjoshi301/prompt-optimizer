import dataclasses
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from optimizer.domain.common.hashing import is_hash, length_prefixed_hash
from optimizer.domain.common.ids import ExperimentId, PromptVersionId
from optimizer.domain.prompts.template import TemplateSyntaxError
from optimizer.domain.prompts.version import (
    PromptVersion,
    TargetLayers,
    VersionSource,
    prompt_content_hash,
)

EXP = ExperimentId(uuid.UUID("0190a0b0-0000-7000-8000-00000000000e"))
V1 = PromptVersionId(uuid.UUID("0190a0b0-0000-7000-8000-000000000001"))
V2 = PromptVersionId(uuid.UUID("0190a0b0-0000-7000-8000-000000000002"))
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=UTC)


def make(**overrides: Any) -> PromptVersion:
    args: dict[str, Any] = {
        "id": V1,
        "experiment_id": EXP,
        "system_text": "You extract {{field}}.",
        "user_template": "Document: {{doc}}",
        "source": VersionSource.USER,
        "created_at": NOW,
    }
    args.update(overrides)
    return PromptVersion.create(**args)


class TestContentHash:
    def test_uses_the_lld_03_recipe(self) -> None:
        assert prompt_content_hash("s", "u") == length_prefixed_hash("v1", "s", "u")

    def test_version_hash_is_set_and_valid(self) -> None:
        assert is_hash(make().content_hash)

    def test_same_text_same_hash_regardless_of_metadata(self) -> None:
        a = make()
        b = make(id=V2, source=VersionSource.OPTIMIZER, rationale="tighter", parent_id=V1)
        assert a.content_hash == b.content_hash

    def test_whitespace_changes_the_hash(self) -> None:
        assert make().content_hash != make(user_template="Document: {{doc}} ").content_hash

    def test_swapping_layers_changes_the_hash(self) -> None:
        a = make(system_text="A", user_template="B")
        b = make(system_text="B", user_template="A")
        assert a.content_hash != b.content_hash


class TestInvariants:
    def test_text_is_stored_byte_exact(self) -> None:
        text = "  Line\r\n\tnext  "
        assert make(user_template=text).user_template == text

    def test_invalid_template_is_rejected(self) -> None:
        with pytest.raises(TemplateSyntaxError):
            make(user_template="broken {{")

    def test_invalid_system_template_is_rejected(self) -> None:
        with pytest.raises(TemplateSyntaxError):
            make(system_text="{{1bad}}")

    def test_tampered_hash_is_rejected(self) -> None:
        good = make()
        with pytest.raises(ValueError, match="content_hash"):
            dataclasses.replace(good, user_template="changed")

    def test_naive_datetime_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            make(created_at=datetime(2026, 11, 17, 12, 0))

    def test_own_parent_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="own parent"):
            make(parent_id=V1)

    def test_is_immutable(self) -> None:
        version = make()
        with pytest.raises(dataclasses.FrozenInstanceError):
            version.system_text = "x"  # type: ignore[misc]


class TestVariablesAndDefaults:
    def test_variables_from_both_layers_sorted(self) -> None:
        assert make().variables == ("doc", "field")

    def test_defaults(self) -> None:
        version = make()
        assert version.target_layers is TargetLayers.NONE
        assert version.parent_id is None
        assert version.rationale is None

    def test_enum_values_match_db_03(self) -> None:
        assert {s.value for s in VersionSource} == {"user", "optimizer", "import"}
        assert {t.value for t in TargetLayers} == {"system", "user", "both", "none"}
