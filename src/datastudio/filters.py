from __future__ import annotations

from typing import Any

from .dashboard_indexer import IndexedFilter


def summarize_filters(
    filter_controls: list[IndexedFilter],
    active_filters: dict[str, list[str]],
) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    option_sets: dict[str, set[str]] = {}
    for control in filter_controls:
        summary = grouped.get(control.dimension)
        if summary is None:
            summary = {
                "dimension": control.dimension,
                "dimension_key": control.dimension_key,
                "scope": [],
                "page_ids": [],
                "multi_select": control.multi_select,
                "active_values": active_filters.get(control.dimension, []),
            }
            grouped[control.dimension] = summary
            option_sets[control.dimension] = set()

        if control.scope not in summary["scope"]:
            summary["scope"].append(control.scope)
        if control.page_id and control.page_id not in summary["page_ids"]:
            summary["page_ids"].append(control.page_id)
        option_sets[control.dimension].update(control.option_values)
        summary["multi_select"] = bool(summary["multi_select"]) or control.multi_select

    summarized: list[dict[str, Any]] = []
    for dimension in sorted(grouped.keys(), key=str.casefold):
        summary = grouped[dimension]
        options = sorted(option_sets[dimension], key=str.casefold)
        summary["option_count"] = len(options)
        summary["options"] = options
        summarized.append(summary)
    return summarized


def resolve_filter_dimension(filter_controls: list[IndexedFilter], token: str) -> str:
    cleaned = " ".join(token.split())
    if not cleaned:
        raise RuntimeError("Filter dimension cannot be empty.")
    if not filter_controls:
        raise RuntimeError(
            "No discoverable filters found. Run 'datastudio filters' first."
        )

    normalized = cleaned.casefold()
    exact_matches = [
        control.dimension
        for control in filter_controls
        if control.dimension.casefold() == normalized
        or control.dimension_key.casefold() == normalized
        or control.component_id.casefold() == normalized
    ]
    if exact_matches:
        return exact_matches[0]

    candidates = sorted(
        {
            control.dimension
            for control in filter_controls
            if normalized in control.dimension.casefold()
            or normalized in control.dimension_key.casefold()
        },
        key=str.casefold,
    )
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        raise RuntimeError(
            f"Dimension '{cleaned}' is ambiguous. Matches: {', '.join(candidates)}"
        )
    available = sorted(
        {control.dimension for control in filter_controls}, key=str.casefold
    )
    raise RuntimeError(
        f"Unknown filter dimension '{cleaned}'. "
        f"Run 'datastudio filters' for discoverable dimensions. "
        f"Available: {', '.join(available)}"
    )


def normalize_filter_values(values: list[str], allowed_values: list[str]) -> list[str]:
    allowed_lookup = {value.casefold(): value for value in allowed_values}
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        token = str(raw).strip()
        if not token:
            continue
        if allowed_lookup:
            match = allowed_lookup.get(token.casefold())
            if match is None:
                raise RuntimeError(
                    f"Filter value '{token}' is not valid. Valid values: {', '.join(allowed_values)}"
                )
            token = match
        key = token.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(token)
    if not normalized:
        raise RuntimeError("At least one non-empty filter value is required.")
    return normalized


def filter_controls_for_page(
    filter_controls: list[IndexedFilter],
    page_id: str,
) -> list[IndexedFilter]:
    return [
        control
        for control in filter_controls
        if control.scope == "global" or control.page_id == page_id
    ]


def build_active_filter_clauses(
    active_filters: dict[str, list[str]],
    filter_controls: list[IndexedFilter],
) -> list[dict[str, Any]]:
    """Build canvas-filter entries for user-selected active filters.

    These are appended to the component request's `filters` array with
    isCanvasFilter=true, matching the shape the Looker Studio UI emits when
    the user interacts with a filter chip. Captured from the live UI via
    Playwright (see plan docs): include=true for a selection, simple
    filterExpression (no OR wrapper, no numberValues key, no aggregation).
    """
    if not active_filters:
        return []

    dim_to_control: dict[str, IndexedFilter] = {}
    for control in filter_controls:
        dim_to_control.setdefault(control.dimension, control)

    clauses: list[dict[str, Any]] = []
    for dimension, values in active_filters.items():
        if not values:
            continue
        control = dim_to_control.get(dimension)
        dimension_key = control.dimension_key if control else dimension
        source_field = control.source_field if control else ""

        filter_expression: dict[str, Any] = {
            "include": True,
            "conceptType": 0,
            "concept": {
                "name": dimension_key,
                "ns": _DEFAULT_TABLE_NAMESPACE,
            },
        }
        if source_field:
            filter_expression["queryTimeTransformation"] = {
                "dataTransformation": {
                    "sourceFieldName": source_field,
                }
            }
        filter_expression["filterConditionType"] = "IN"
        filter_expression["stringValues"] = list(values)

        clauses.append(
            {
                "filterDefinition": {
                    "filterExpression": filter_expression,
                },
                "dataSubsetNs": {
                    "datasetNs": _DEFAULT_DATASET_NAMESPACE,
                    "tableNs": _DEFAULT_TABLE_NAMESPACE,
                    "contextNs": "c0",
                },
                "version": 3,
                "isCanvasFilter": True,
            }
        )
    return clauses


_DEFAULT_DATASET_NAMESPACE = "d0"
_DEFAULT_TABLE_NAMESPACE = "t0"


def coerce_active_filters(value: Any) -> dict[str, list[str]]:
    if isinstance(value, dict):
        normalized: dict[str, list[str]] = {}
        for key, raw_values in value.items():
            if raw_values is None:
                vals: list[str] = []
            elif isinstance(raw_values, list):
                vals = [str(item) for item in raw_values]
            else:
                vals = [str(raw_values)]
            normalized[str(key)] = vals
        return normalized
    if isinstance(value, list):
        return {"selected": [str(item) for item in value]}
    return {}
