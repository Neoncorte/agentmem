from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class ResolvedEntity:
    action: Literal["create", "merge"]
    entity_uuid: str
    canonical_name: str
    aliases: list[str]
    summary: str
    entity_type: str | None
    name_embedding: list[float] | None = None


@dataclass(frozen=True)
class ResolvedFact:
    action: Literal["create", "merge"]
    fact_uuid: str
    source_entity_uuid: str
    target_entity_uuid: str
    predicate: str
    fact: str
    fact_hash: str
    fact_embedding: list[float] | None = None
    valid_at: object = None
    invalid_at: object = None
