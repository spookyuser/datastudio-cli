from __future__ import annotations

from dataclasses import replace
from typing import Any

from .components import _is_human_name
from .component_data import extract_filter_definitions, fetch_component_result_data
from .models import Component, ConceptField, ValueData


def _best_concept_label(field: ConceptField) -> str:
    if field.display_name and _is_human_name(field.display_name):
        return field.display_name
    if field.source_field and _is_human_name(field.source_field):
        return field.source_field
    return field.concept or ""


def _component_to_dict(comp: Component) -> dict[str, Any]:
    return {
        "component_id": comp.component_id,
        "datasource_id": comp.datasource_id,
        "type": comp.type,
        "raw_type": comp.raw_type,
        "dimensions": [
            {
                "concept": f.concept,
                "display_name": f.display_name,
                "source_field": f.source_field,
                **({"aggregation": f.aggregation} if f.aggregation is not None else {}),
            }
            for f in comp.dimensions
        ],
        "metrics": [
            {
                "concept": f.concept,
                "display_name": f.display_name,
                "source_field": f.source_field,
                **({"aggregation": f.aggregation} if f.aggregation is not None else {}),
            }
            for f in comp.metrics
        ],
        "filters": comp.filters,
        "required_filters": comp.required_filters,
        "concept_defs": comp.concept_defs,
        "extra_datasource_ids": comp.extra_datasource_ids,
        **({"blend_config": comp.blend_config} if comp.blend_config else {}),
    }


def attach_component_values(
    *,
    report_id: str,
    page_id: str,
    payload: dict[str, Any],
    components: list[Component],
    active_filter_clauses: list[dict[str, Any]] | None = None,
) -> list[Component]:
    value_map = _fetch_component_value_map(
        report_id=report_id,
        page_id=page_id,
        payload=payload,
        components=components,
        active_filter_clauses=active_filter_clauses,
    )
    global_names = _build_global_concept_name_map(payload)
    attached: list[Component] = []
    for comp in components:
        raw_vd = _empty_value_data()
        if comp.component_id:
            raw_vd = _normalize_value_data(value_map.get(comp.component_id))
        raw_vd = _remap_value_data_columns(raw_vd, comp, global_names)
        vd = ValueData(
            columns=raw_vd["columns"],
            rows=raw_vd["rows"],
            row_count=raw_vd["row_count"],
            error=raw_vd.get("error"),
        )
        attached.append(replace(comp, value_data=vd))
    return attached


def _fetch_component_value_map(
    *,
    report_id: str,
    page_id: str,
    payload: dict[str, Any],
    components: list[Component],
    active_filter_clauses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    filter_defs = extract_filter_definitions(payload)
    raw_components = [_component_to_dict(c) for c in components]
    try:
        raw = fetch_component_result_data(
            report_id=report_id,
            page_id=page_id,
            components=raw_components,
            filter_definitions=filter_defs,
            active_filter_clauses=active_filter_clauses,
        )
    except Exception as exc:
        message = str(exc) or "Failed to fetch component values."
        return {
            comp.component_id: {"error": message}
            for comp in components
            if comp.component_id
        }
    return _coerce_value_map(raw)


def _coerce_value_map(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        if "components" in raw and isinstance(raw["components"], list):
            raw = raw["components"]
        else:
            return {
                str(component_id): value
                for component_id, value in raw.items()
                if isinstance(component_id, str)
            }
    if not isinstance(raw, list):
        return {}

    output: dict[str, Any] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        component_id = str(
            item.get("component_id") or item.get("componentId") or item.get("id") or ""
        )
        if not component_id:
            continue
        if isinstance(item.get("value_data"), dict):
            value_data = dict(item["value_data"])
            if "error" not in value_data and item.get("error") is not None:
                value_data["error"] = item.get("error")
            output[component_id] = value_data
            continue
        output[component_id] = item
    return output


def _empty_value_data(*, error: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "columns": [],
        "rows": [],
        "row_count": 0,
    }
    if error:
        payload["error"] = error
    return payload


def _normalize_value_data(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return _empty_value_data()

    source = raw.get("value_data") if isinstance(raw.get("value_data"), dict) else raw
    columns = source.get("columns")
    rows = source.get("rows")
    row_count = source.get("row_count")
    error = source.get("error")

    normalized_columns = (
        [str(item) for item in columns] if isinstance(columns, list) else []
    )
    normalized_rows = rows if isinstance(rows, list) else []
    if isinstance(row_count, int):
        normalized_row_count = row_count
    else:
        normalized_row_count = len(normalized_rows)

    normalized = _empty_value_data()
    normalized["columns"] = normalized_columns
    normalized["rows"] = normalized_rows
    normalized["row_count"] = normalized_row_count
    if error:
        normalized["error"] = str(error)
    return normalized


def _build_global_concept_name_map(payload: dict[str, Any]) -> dict[str, str]:
    """Build concept name -> display name map from ALL components in the report."""
    name_map: dict[str, str] = {}
    # Track sourceFieldName -> concept for concepts without displayName
    source_field_map: dict[str, str] = {}
    # Track sourceFieldName -> displayName from concepts that DO have a displayName
    source_to_display: dict[str, str] = {}
    # Track concept -> sourceFieldName for all concepts
    concept_to_source: dict[str, str] = {}
    report_config = payload.get("reportConfig", {})
    report = report_config.get("report", {})

    def _scan_concept_def(concept: str, cd: dict[str, Any]) -> None:
        qt = cd.get("queryTimeTransformation", {})
        sfn = qt.get("dataTransformation", {}).get("sourceFieldName")
        dn = qt.get("displayTransformation", {}).get("displayName")
        if isinstance(sfn, str) and sfn.strip():
            concept_to_source.setdefault(concept, sfn.strip())
        if isinstance(dn, str) and dn.strip():
            name_map.setdefault(concept, dn.strip())
            if isinstance(sfn, str) and sfn.strip():
                source_to_display.setdefault(sfn.strip(), dn.strip())
            return
        if isinstance(sfn, str) and sfn.strip() and _is_human_name(sfn.strip()):
            source_field_map.setdefault(concept, sfn.strip())

    def _scan_components(components: list[dict[str, Any]]) -> None:
        for comp in components:
            for cd in comp.get("conceptDefs", []):
                if not isinstance(cd, dict):
                    continue
                concept = cd.get("name", "")
                if not concept:
                    continue
                _scan_concept_def(concept, cd)

    # Report-level components
    _scan_components(report.get("componentConfig", []))
    # Page-level components
    for page_obj in report_config.get("page", []):
        _scan_components(page_obj.get("page", {}).get("componentConfig", []))

    # Scan data view resources (blend field definitions)
    resource = report.get("resource", {})
    dvr = resource.get("dataViewResource", {})
    if isinstance(dvr, dict):
        for entry in dvr.get("entry", []):
            if not isinstance(entry, dict):
                continue
            block_ds = entry.get("value", {}).get("blockDatasource", {})
            ds_block = block_ds.get("datasourceBlock", {})
            for field_def in ds_block.get("fields", []):
                if not isinstance(field_def, dict):
                    continue
                field_name = field_def.get("field", {}).get("name", "")
                if field_name:
                    _scan_concept_def(field_name, field_def)

    # Scan datasource connector specs for field schemas
    connector_display: dict[str, str] = {}
    ds_resource = resource.get("datasource", {})
    if isinstance(ds_resource, dict):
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
                    name_map.setdefault(field_name, dn.strip())
                    connector_display.setdefault(field_name, dn.strip())

    # Apply sourceFieldName fallback for concepts not resolved via displayName
    for concept, sfn in source_field_map.items():
        name_map.setdefault(concept, sfn)

    # Resolve concepts that share a sourceField with a concept that has a displayName
    for concept, sfn in concept_to_source.items():
        if concept not in name_map:
            if sfn in source_to_display:
                name_map[concept] = source_to_display[sfn]
            elif sfn in connector_display:
                name_map[concept] = connector_display[sfn]

    return name_map


def _remap_value_data_columns(
    value_data: dict[str, Any],
    comp: Component,
    global_names: dict[str, str] | None = None,
) -> dict[str, Any]:
    columns = value_data.get("columns")
    if not columns:
        return value_data
    concept_map: dict[str, str] = {}
    for field in (*comp.dimensions, *comp.metrics):
        label = _best_concept_label(field)
        if field.concept and label and field.concept != label:
            concept_map[field.concept] = label
    # Fall back to global display names for unresolved columns
    if global_names:
        for col in columns:
            if col not in concept_map and col in global_names:
                concept_map[col] = global_names[col]
    if not concept_map:
        return value_data
    remapped = [concept_map.get(col, col) for col in columns]
    if remapped == columns:
        return value_data
    return {**value_data, "columns": remapped}
