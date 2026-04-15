from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ConceptField:
    concept: str
    display_name: str | None = None
    source_field: str | None = None
    aggregation: int | None = None


@dataclass(frozen=True)
class ValueData:
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    row_count: int = 0
    error: str | None = None


@dataclass(frozen=True)
class Component:
    index: int
    component_id: str
    name: str
    type: str
    raw_type: str | None
    scope: str
    datasource_id: str | None
    dimensions: list[ConceptField] = field(default_factory=list)
    metrics: list[ConceptField] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)
    required_filters: list[str] = field(default_factory=list)
    text: str | None = None
    value_data: ValueData | None = None
    concept_defs: list[dict[str, Any]] = field(default_factory=list)
    extra_datasource_ids: list[str] = field(default_factory=list)
    blend_config: dict[str, Any] | None = None
