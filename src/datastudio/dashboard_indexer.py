from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any

from .api_client import extract_report_id, fetch_report_payload


def has_datasource(component: dict[str, Any]) -> bool:
    if component.get("datasourceId"):
        return True
    dataset_id = (
        component.get("propertyConfig", {})
        .get("componentProperty", {})
        .get("dataset", {})
        .get("datasetId")
    )
    return bool(dataset_id)


@dataclass(frozen=True)
class IndexedPage:
    page_id: str
    name: str
    is_divider: bool
    datasource_component_count: int
    source_position: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IndexedPage:
        return cls(
            page_id=data["page_id"],
            name=data["name"],
            is_divider=bool(data["is_divider"]),
            datasource_component_count=int(data["datasource_component_count"]),
            source_position=int(data["source_position"]),
        )


@dataclass(frozen=True)
class IndexedFilter:
    component_id: str
    dimension_key: str
    dimension: str
    source_field: str
    scope: str
    page_id: str | None
    page_name: str | None
    multi_select: bool
    option_values: list[str]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IndexedFilter:
        return cls(
            component_id=data["component_id"],
            dimension_key=data["dimension_key"],
            dimension=data.get("dimension") or data["dimension_key"],
            source_field=data.get("source_field", ""),
            scope=data.get("scope") or "global",
            page_id=data.get("page_id"),
            page_name=data.get("page_name"),
            multi_select=bool(data.get("multi_select", True)),
            option_values=[
                str(v) for v in data.get("option_values", []) if str(v).strip()
            ],
        )


@dataclass(frozen=True)
class IndexedDashboard:
    session_id: str
    connected_at: str
    dashboard_url: str
    report_id: str
    title: str
    pages: list[IndexedPage]
    filters: list[IndexedFilter] = field(default_factory=list)
    active_filters: dict[str, list[str]] = field(default_factory=dict)
    staff_count: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> IndexedDashboard:
        staff_count_raw = data.get("staff_count")
        return cls(
            session_id=data["session_id"],
            connected_at=data["connected_at"],
            dashboard_url=data["dashboard_url"],
            report_id=data["report_id"],
            title=data["title"],
            pages=[IndexedPage.from_dict(p) for p in data.get("pages", [])],
            filters=[IndexedFilter.from_dict(f) for f in data.get("filters", [])],
            active_filters={
                str(k): [str(v) for v in vs if str(v).strip()]
                for k, vs in data.get("active_filters", {}).items()
            },
            staff_count=staff_count_raw if isinstance(staff_count_raw, int) else None,
        )


def build_dashboard_index(dashboard_url: str, session_id: str) -> IndexedDashboard:
    report_id = extract_report_id(dashboard_url)
    payload = fetch_report_payload(report_id)

    report_config = payload.get("reportConfig", {})
    title = report_config.get("shareable", {}).get("name") or report_id

    report_pages = report_config.get("page", [])
    pages_by_id = {
        page_obj.get("pageId"): page_obj.get("page", {})
        for page_obj in report_pages
        if page_obj.get("pageId")
    }

    component_counts = {
        page_id: count_datasource_components(page_data)
        for page_id, page_data in pages_by_id.items()
    }

    nav_items = report_config.get("navigationInfo", {}).get("navItems", [])
    deduped_pages = deduplicate_pages(nav_items, component_counts)

    filters = extract_filter_controls(report_config)

    return IndexedDashboard(
        session_id=session_id,
        connected_at=datetime.now(timezone.utc).isoformat(),
        dashboard_url=dashboard_url,
        report_id=report_id,
        title=title,
        pages=deduped_pages,
        filters=filters,
        active_filters={},
        staff_count=None,
    )


def count_datasource_components(page_data: dict[str, Any]) -> int:
    return sum(1 for c in page_data.get("componentConfig", []) if has_datasource(c))


def deduplicate_pages(
    nav_items: list[dict[str, Any]],
    component_counts: dict[str, int],
) -> list[IndexedPage]:
    deduped: list[IndexedPage] = []
    key_to_pos: dict[str, int] = {}

    for position, item in enumerate(nav_items, start=1):
        nav_page = item.get("page", {})
        if nav_page.get("hiddenFromViewer"):
            continue

        page_id = nav_page.get("pageId")
        if not page_id:
            continue
        raw_name = nav_page.get("displayName", "")
        name = " ".join(raw_name.split())
        page_key = name.casefold()
        datasource_count = component_counts.get(page_id, 0)
        candidate = IndexedPage(
            page_id=page_id,
            name=name,
            is_divider=datasource_count == 0,
            datasource_component_count=datasource_count,
            source_position=position,
        )

        existing_pos = key_to_pos.get(page_key)
        if existing_pos is None:
            key_to_pos[page_key] = len(deduped)
            deduped.append(candidate)
            continue

        existing = deduped[existing_pos]
        if existing.is_divider and not candidate.is_divider:
            deduped[existing_pos] = candidate

    return deduped


def get_page_components(
    payload: dict[str, Any], page_id: str
) -> list[dict[str, Any]] | None:
    pages = payload.get("reportConfig", {}).get("page", [])
    for page_item in pages:
        if page_item.get("pageId") != page_id:
            continue
        page_data = page_item.get("page", {})
        return page_data.get("componentConfig", [])
    return None


def get_global_filter_components(payload: dict[str, Any]) -> list[dict[str, Any]]:
    report = payload.get("reportConfig", {}).get("report", {})
    components = report.get("componentConfig", [])
    if not isinstance(components, list):
        return []
    return [
        item
        for item in components
        if isinstance(item, dict) and item.get("type") == "dimension-filter"
    ]


def refresh_dashboard_filters(session: IndexedDashboard) -> IndexedDashboard:
    refreshed = build_dashboard_index(session.dashboard_url, session.session_id)
    return replace(
        session,
        report_id=refreshed.report_id,
        title=refreshed.title,
        pages=refreshed.pages,
        filters=refreshed.filters,
        active_filters=normalize_active_filters(
            session.active_filters, refreshed.filters
        ),
        staff_count=refreshed.staff_count,
    )


def normalize_active_filters(
    active_filters: dict[str, list[str]],
    available_filters: list[IndexedFilter],
) -> dict[str, list[str]]:
    if not active_filters:
        return {}

    if not available_filters:
        cleaned: dict[str, list[str]] = {}
        for dimension, values in active_filters.items():
            deduped = deduplicate_preserving_order(values)
            if deduped:
                cleaned[dimension] = deduped
        return cleaned

    dimension_lookup: dict[str, str] = {}
    for item in available_filters:
        canonical = item.dimension
        dimension_lookup.setdefault(item.dimension.casefold(), canonical)
        dimension_lookup.setdefault(item.dimension_key.casefold(), canonical)

    normalized: dict[str, list[str]] = {}
    for raw_dimension, raw_values in active_filters.items():
        canonical = dimension_lookup.get(raw_dimension.casefold())
        deduped = deduplicate_preserving_order(raw_values)
        if deduped:
            target_dimension = canonical if canonical is not None else raw_dimension
            existing = normalized.get(target_dimension, [])
            normalized[target_dimension] = deduplicate_preserving_order(
                existing + deduped
            )
    return normalized


def _build_connector_display_names(
    report_section: dict[str, Any],
) -> dict[str, str]:
    """Build field name -> display name map from datasource connector specs."""
    result: dict[str, str] = {}
    ds_resource = report_section.get("resource", {}).get("datasource", {})
    if not isinstance(ds_resource, dict):
        return result
    for entry in ds_resource.get("entry", []):
        if not isinstance(entry, dict):
            continue
        ds_value = entry.get("value", {})
        for field_def in ds_value.get("connectorSpec", {}).get("field", []):
            if not isinstance(field_def, dict):
                continue
            field_name = field_def.get("name", "")
            dn = field_def.get("displayName", "")
            if field_name and isinstance(dn, str) and dn.strip():
                result.setdefault(field_name, dn.strip())
    return result


def extract_filter_controls(report_config: dict[str, Any]) -> list[IndexedFilter]:
    report_section = report_config.get("report", {})
    report_concepts = map_concept_defs(report_section.get("conceptDefs", []))
    option_hints = collect_filter_option_hints(
        report_section.get("resource", {}).get("filter", {}).get("entry", [])
    )

    # Build a global concept map from all pages for better dimension name resolution
    global_concepts: dict[str, dict[str, Any]] = {}
    for page_obj in report_config.get("page", []):
        for comp in page_obj.get("page", {}).get("componentConfig", []):
            for cd in comp.get("conceptDefs", []):
                if isinstance(cd, dict) and cd.get("name"):
                    global_concepts.setdefault(cd["name"], cd)

    # Build connector spec display name map for fallback resolution
    connector_display_names = _build_connector_display_names(report_section)

    filters: list[IndexedFilter] = []
    seen: set[tuple[str, str, str | None]] = set()

    def append_filter(
        component: dict[str, Any],
        *,
        scope: str,
        page_id: str | None,
        page_name: str | None,
    ) -> None:
        if component.get("type") != "dimension-filter":
            return
        parsed = parse_filter_component(
            component,
            scope=scope,
            page_id=page_id,
            page_name=page_name,
            report_concepts=report_concepts,
            option_hints=option_hints,
            global_concepts=global_concepts,
            connector_display_names=connector_display_names,
        )
        if parsed is None:
            return
        dedupe_key = (parsed.dimension_key.casefold(), parsed.scope, parsed.page_id)
        if dedupe_key in seen:
            return
        seen.add(dedupe_key)
        filters.append(parsed)

    for component in report_section.get("componentConfig", []):
        append_filter(component, scope="global", page_id=None, page_name=None)

    for page_obj in report_config.get("page", []):
        page = page_obj.get("page", {})
        page_id = page_obj.get("pageId")
        page_name = " ".join((page.get("displayName") or "").split()) or None
        for component in page.get("componentConfig", []):
            append_filter(
                component,
                scope="page",
                page_id=page_id,
                page_name=page_name,
            )

    return filters


def parse_filter_component(
    component: dict[str, Any],
    *,
    scope: str,
    page_id: str | None,
    page_name: str | None,
    report_concepts: dict[str, dict[str, Any]],
    option_hints: dict[str, set[str]],
    global_concepts: dict[str, dict[str, Any]] | None = None,
    connector_display_names: dict[str, str] | None = None,
) -> IndexedFilter | None:
    component_id = str(component.get("componentId") or "").strip()
    if not component_id:
        return None

    props = component.get("propertyConfig", {}).get("componentProperty", {})
    dimension_name = None
    for labeled in props.get("dimensions", {}).get("labeledConcepts", []):
        concept_names = labeled.get("value", {}).get("conceptNames", [])
        if concept_names:
            dimension_name = str(concept_names[0]).strip()
            if dimension_name:
                break
    if not dimension_name:
        return None

    local_concepts = map_concept_defs(component.get("conceptDefs", []))
    concept_def = (
        local_concepts.get(dimension_name)
        or report_concepts.get(dimension_name)
        or (global_concepts or {}).get(dimension_name)
        or {}
    )
    query_transformation = concept_def.get("queryTimeTransformation", {})
    data_transformation = query_transformation.get("dataTransformation", {})
    source_field = str(data_transformation.get("sourceFieldName") or "").strip()
    display_name = str(
        query_transformation.get("displayTransformation", {}).get("displayName") or ""
    ).strip()

    # Resolve dimension label with connector spec fallback
    connector_label = ""
    if connector_display_names:
        connector_label = connector_display_names.get(
            source_field, ""
        ) or connector_display_names.get(dimension_name, "")

    dimension_label = (
        display_name
        or (source_field if source_field and not source_field.startswith("_") else "")
        or connector_label
        or dimension_name
    )

    options: set[str] = set()
    for key in (dimension_name, source_field):
        if key:
            options.update(option_hints.get(key, set()))
    options.update(
        extract_default_filter_values(props.get("dimensionFilterProperty", {}))
    )

    dimension_filter_property = props.get("dimensionFilterProperty", {})
    single_select = bool(dimension_filter_property.get("singleSelect"))

    return IndexedFilter(
        component_id=component_id,
        dimension_key=dimension_name,
        dimension=dimension_label,
        source_field=source_field,
        scope=scope,
        page_id=page_id,
        page_name=page_name,
        multi_select=not single_select,
        option_values=sorted(options, key=str.casefold),
    )


def map_concept_defs(concept_defs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    mapped: dict[str, dict[str, Any]] = {}
    for concept in concept_defs:
        name = str(concept.get("name") or "").strip()
        if name:
            mapped[name] = concept
    return mapped


def collect_filter_option_hints(
    filter_entries: list[dict[str, Any]],
) -> dict[str, set[str]]:
    hints: dict[str, set[str]] = {}
    for entry in filter_entries:
        definition = entry.get("value", {}).get("filterDefinition")
        if definition:
            walk_filter_definition(definition, hints)
    return hints


def walk_filter_definition(
    definition: dict[str, Any],
    hints: dict[str, set[str]],
) -> None:
    expression = definition.get("filterExpression")
    if expression:
        concept_name = str(expression.get("concept", {}).get("name") or "").strip()
        source_field = str(
            expression.get("queryTimeTransformation", {})
            .get("dataTransformation", {})
            .get("sourceFieldName")
            or ""
        ).strip()
        values = [
            str(value).strip()
            for value in expression.get("stringValues", [])
            if str(value).strip() and str(value).strip().lower() != "null"
        ]
        values.extend(
            str(value).strip() for value in expression.get("numberValues", [])
        )
        values = [value for value in values if value]
        if values:
            if concept_name:
                hints.setdefault(concept_name, set()).update(values)
            if source_field:
                hints.setdefault(source_field, set()).update(values)

    for branch in ("and", "or"):
        nested = definition.get(branch, {}).get("filterDefinitions", [])
        for child in nested:
            walk_filter_definition(child, hints)


def extract_default_filter_values(
    dimension_filter_property: dict[str, Any],
) -> set[str]:
    raw_selection = dimension_filter_property.get("defaultSelection")
    if raw_selection is None:
        return set()
    values: set[str] = set()
    stack: list[Any] = [raw_selection]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            stack.extend(current.values())
            continue
        if isinstance(current, list):
            stack.extend(current)
            continue
        if isinstance(current, (str, int, float)):
            token = str(current).strip()
            if token and token.lower() != "null":
                values.add(token)
    return values


def deduplicate_preserving_order(values: list[str]) -> list[str]:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        token = str(value).strip()
        if not token:
            continue
        key = token.casefold()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(token)
    return deduped
