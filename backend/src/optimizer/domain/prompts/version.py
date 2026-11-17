"""Immutable prompt versions (LLD-02, DB-03, PRM-01, PRM-04, PRM-05, PAT-12).

A version is an insert-only snapshot of the two prompt layers. Its content hash
covers only the text, so two versions with the same text are the same content
and the use case reuses the existing one instead of inserting (PRM-04).
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Self

from optimizer.domain.common.hashing import length_prefixed_hash
from optimizer.domain.common.ids import ExperimentId, PromptVersionId, UserId
from optimizer.domain.prompts.template import ParsedTemplate, parse_template

CONTENT_HASH_VERSION = "v1"


class VersionSource(StrEnum):
    USER = "user"
    OPTIMIZER = "optimizer"
    IMPORT = "import"


class TargetLayers(StrEnum):
    """Which layer an optimizer candidate was allowed to change. NONE for user edits."""

    SYSTEM = "system"
    USER = "user"
    BOTH = "both"
    NONE = "none"


def prompt_content_hash(system_text: str, user_template: str) -> str:
    """LLD-03 content hash over both layers, byte-exact."""
    return length_prefixed_hash(CONTENT_HASH_VERSION, system_text, user_template)


@dataclass(frozen=True, slots=True)
class PromptVersion:
    id: PromptVersionId
    experiment_id: ExperimentId
    system_text: str
    user_template: str
    content_hash: str
    parent_id: PromptVersionId | None
    source: VersionSource
    target_layers: TargetLayers
    rationale: str | None
    created_by: UserId | None
    created_at: datetime
    system: ParsedTemplate = field(init=False, repr=False, compare=False)
    user: ParsedTemplate = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        # Parsing both layers proves the version is renderable (TemplateSyntaxError otherwise).
        object.__setattr__(self, "system", parse_template(self.system_text))
        object.__setattr__(self, "user", parse_template(self.user_template))
        if self.content_hash != prompt_content_hash(self.system_text, self.user_template):
            raise ValueError("content_hash does not match the prompt text")
        if self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        if self.parent_id == self.id:
            raise ValueError("a version can't be its own parent")

    @classmethod
    def create(
        cls,
        *,
        id: PromptVersionId,
        experiment_id: ExperimentId,
        system_text: str,
        user_template: str,
        source: VersionSource,
        created_at: datetime,
        parent_id: PromptVersionId | None = None,
        target_layers: TargetLayers = TargetLayers.NONE,
        rationale: str | None = None,
        created_by: UserId | None = None,
    ) -> Self:
        """Build a new version and compute its content hash."""
        return cls(
            id=id,
            experiment_id=experiment_id,
            system_text=system_text,
            user_template=user_template,
            content_hash=prompt_content_hash(system_text, user_template),
            parent_id=parent_id,
            source=source,
            target_layers=target_layers,
            rationale=rationale,
            created_by=created_by,
            created_at=created_at,
        )

    @property
    def variables(self) -> tuple[str, ...]:
        """Sorted names used in either layer (stored as DB-03 ``variables``)."""
        return tuple(sorted(self.system.variables | self.user.variables))
