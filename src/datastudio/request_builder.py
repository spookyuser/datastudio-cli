from __future__ import annotations

import re
from typing import Any


_COMPONENT_RESULT_ROW_LIMIT = 500
_DEFAULT_DATASET_NAMESPACE = "d0"
_DEFAULT_TABLE_NAMESPACE = "t0"

_SCORECARD_TYPES = {
    "kpi-metric",
    "gauge-viz",
    "gs://jjbuckley-datastudio/lighthouse-gauge\xa0lhGauge",
    "google://devrel/googlecharts\xa0gauge",
}


def component_id(component: dict[str, Any]) -> str:
    return str(
        component.get("component_id") or component.get("componentId") or ""
    ).strip()


def build_component_request_body(
    *,
    report_id: str,
    page_id: str,
    component: dict[str, Any],
    filter_definitions: dict[str, dict[str, Any]] | None = None,
    active_filter_clauses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "dataRequest": [
            _build_component_data_request(
                report_id=report_id,
                page_id=page_id,
                component=component,
                filter_definitions=filter_definitions,
                active_filter_clauses=active_filter_clauses,
            )
        ]
    }


def _build_concept_def_map(component: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw_defs = component.get("concept_defs") or component.get("conceptDefs") or []
    if not isinstance(raw_defs, list):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for cd in raw_defs:
        if isinstance(cd, dict) and cd.get("name"):
            result[cd["name"]] = cd
    return result


def _is_scorecard_type(display_type: str) -> bool:
    return display_type in _SCORECARD_TYPES


def _build_component_data_request(
    *,
    report_id: str,
    page_id: str,
    component: dict[str, Any],
    filter_definitions: dict[str, dict[str, Any]] | None = None,
    active_filter_clauses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    comp_id = component_id(component)
    datasource_id = str(component.get("datasource_id") or "").strip()
    if not datasource_id:
        raise RuntimeError("Component has no datasource_id.")
    display_type = str(component.get("raw_type") or component.get("type") or "").strip()
    if not display_type:
        display_type = "table"

    concept_def_map = _build_concept_def_map(component)

    query_fields: list[dict[str, Any]] = []
    seen_fields: set[str] = set()

    for field in list(component.get("dimensions", [])) + list(
        component.get("metrics", [])
    ):
        concept_name = _concept_name_from_field(field)
        if not concept_name:
            continue
        if concept_name in seen_fields:
            continue
        seen_fields.add(concept_name)

        concept_def = concept_def_map.get(concept_name)

        field_item: dict[str, Any] = {
            "name": concept_name,
            "datasetNs": _DEFAULT_DATASET_NAMESPACE,
            "tableNs": _DEFAULT_TABLE_NAMESPACE,
        }

        if concept_def:
            qt = concept_def.get("queryTimeTransformation", {})
            full_dt = qt.get("dataTransformation")
            if isinstance(full_dt, dict) and full_dt:
                field_item["dataTransformation"] = full_dt
            # Include resultTransformation when present
            rt = concept_def.get("resultTransformation")
            if isinstance(rt, dict) and rt:
                field_item["resultTransformation"] = rt
        else:
            source_field = _source_field_from_field(field)
            aggregation = _aggregation_from_field(field)
            if source_field or aggregation is not None:
                dt: dict[str, Any] = {}
                if source_field:
                    dt["sourceFieldName"] = source_field
                if aggregation is not None:
                    dt["aggregation"] = aggregation
                field_item["dataTransformation"] = dt

        query_fields.append(field_item)

    if not query_fields:
        raise RuntimeError("Component has no queryable fields.")

    blend_config = component.get("blend_config")
    if blend_config:
        _assign_blend_dataset_ns(query_fields, blend_config)

    is_blended = blend_config is not None
    resolved_filters = _resolve_component_filters(
        component, filter_definitions, is_blended=is_blended
    )
    ds_filter_overrides = _resolve_ds_filter_overrides(
        component, filter_definitions, is_blended=is_blended
    )
    if active_filter_clauses:
        adjusted = active_filter_clauses
        if is_blended:
            adjusted = [_strip_dataset_ns(c) for c in adjusted]
        resolved_filters = list(resolved_filters) + list(adjusted)

    # Build dataset list — may include multiple datasources for blended data
    datasets = _build_dataset_list(component, datasource_id)

    # Scorecards don't use paginateInfo
    if _is_scorecard_type(display_type):
        paginate_info: dict[str, Any] = {}
    else:
        paginate_info = {
            "startRow": 1,
            "rowsCount": _COMPONENT_RESULT_ROW_LIMIT,
        }

    dataset_spec: dict[str, Any] = {
        "dataset": datasets,
        "queryFields": query_fields,
        "sortData": [],
        "includeRowsCount": not _is_scorecard_type(display_type),
        "relatedDimensionMask": {
            "addDisplay": False,
            "addUniqueId": False,
            "addLatLong": False,
        },
        "paginateInfo": paginate_info,
        "dsFilterOverrides": ds_filter_overrides,
        "filters": resolved_filters,
        "features": [],
        "dateRanges": [],
        "contextNsCount": 1,
        "calculatedField": [],
        "needGeocoding": False,
        "geoFieldMask": [],
        "multipleGeocodeFields": [],
    }
    if blend_config:
        dataset_spec["blendConfig"] = blend_config

    return {
        "requestContext": {
            "reportContext": {
                "reportId": report_id,
                "pageId": page_id,
                "mode": 1,
                "componentId": comp_id,
                "displayType": display_type,
            },
            "requestMode": 0,
        },
        "datasetSpec": dataset_spec,
        "role": "main",
    }


_DV_SUFFIX_RE = re.compile(r"_dv(\d+)$")


def _collect_join_concept_ds(
    node: dict[str, Any], out: dict[str, int], counter: list[int]
) -> None:
    """Map each join-tree concept to its leaf index (dataset array position).

    Nodes are either side-nodes (with "query" or "join" key) or join-nodes
    (with "left"/"right" keys).
    """
    if "left" in node and "right" in node:
        # This is a join node — recurse into left and right sides
        _collect_join_concept_ds(node["left"], out, counter)
        _collect_join_concept_ds(node["right"], out, counter)
    elif "join" in node:
        # Side node wrapping a nested join
        _collect_join_concept_ds(node["join"], out, counter)
    elif "query" in node:
        # Leaf node with a query
        idx = counter[0]
        counter[0] += 1
        for concept in node["query"].get("concepts", []):
            name = concept.get("id", {}).get("name", "")
            if name:
                out[name] = idx


def _assign_blend_dataset_ns(
    query_fields: list[dict[str, Any]],
    blend_config: dict[str, Any],
) -> None:
    """Set datasetNs for blended data query fields."""
    block_ds = blend_config.get("blockDatasource", {})
    ds_block = block_ds.get("datasourceBlock", {})
    fields = ds_block.get("fields", [])
    blocks = block_ds.get("blocks", [])
    if not fields or not blocks:
        return

    # Map join-tree concepts to their leaf index (= dataset array position)
    join = blocks[0].get("treeQueryBlockConfig", {}).get("join", {})
    concept_to_ds_idx: dict[str, int] = {}
    _collect_join_concept_ds(join, concept_to_ds_idx, [0])

    # Map blend field sourceFieldName (= concept in join tree) to dvN suffix
    # Then build dvN → dataset index mapping
    dv_to_ds_idx: dict[int, int] = {}
    for field in fields:
        sfn = (
            field.get("queryTimeTransformation", {})
            .get("dataTransformation", {})
            .get("sourceFieldName", "")
        )
        field_name = field.get("field", {}).get("name", "")
        m = _DV_SUFFIX_RE.search(field_name)
        if m and sfn and sfn in concept_to_ds_idx:
            dv_idx = int(m.group(1))
            dv_to_ds_idx.setdefault(dv_idx, concept_to_ds_idx[sfn])

    for field_item in query_fields:
        dt = field_item.get("dataTransformation", {})
        sfn = dt.get("sourceFieldName", "")
        m = _DV_SUFFIX_RE.search(sfn)
        if m:
            dv_idx = int(m.group(1))
            ds_idx = dv_to_ds_idx.get(dv_idx, dv_idx)
            field_item["datasetNs"] = f"d{ds_idx}"


def _build_dataset_list(
    component: dict[str, Any], primary_datasource_id: str
) -> list[dict[str, Any]]:
    extra_ids = component.get("extra_datasource_ids") or []
    if component.get("blend_config") and extra_ids:
        # For blended data, use the exact list from the join tree (preserving duplicates)
        all_ids = extra_ids
    else:
        all_ids = [primary_datasource_id] + [
            did for did in extra_ids if did != primary_datasource_id
        ]
    return [
        {
            "datasourceId": did,
            "revisionNumber": 0,
            "parameterOverrides": [],
        }
        for did in all_ids
    ]


def _concept_name_from_field(field: Any) -> str:
    if not isinstance(field, dict):
        return ""
    for key in ("concept", "name", "field", "source_field", "display_name"):
        value = field.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _source_field_from_field(field: Any) -> str:
    if not isinstance(field, dict):
        return ""
    value = field.get("source_field")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return ""


def _aggregation_from_field(field: Any) -> int | None:
    if not isinstance(field, dict):
        return None
    value = field.get("aggregation")
    if isinstance(value, int):
        return value
    return None


def _strip_dataset_ns(clause: dict[str, Any]) -> dict[str, Any]:
    """Remove datasetNs from a filter clause for blended data compatibility."""
    subset = clause.get("dataSubsetNs", {})
    if "datasetNs" in subset:
        subset = {k: v for k, v in subset.items() if k != "datasetNs"}
        return {**clause, "dataSubsetNs": subset}
    return clause


def _resolve_filter_ids(
    filter_ids: list[Any],
    filter_definitions: dict[str, dict[str, Any]] | None,
    *,
    is_blended: bool = False,
) -> list[dict[str, Any]]:
    if not filter_ids or not isinstance(filter_ids, list):
        return []
    if not filter_definitions:
        return []
    resolved: list[dict[str, Any]] = []
    for filter_id in filter_ids:
        if not isinstance(filter_id, str) or not filter_id.strip():
            continue
        definition = filter_definitions.get(filter_id.strip())
        if not isinstance(definition, dict):
            continue
        filter_def = definition.get("filterDefinition")
        if not isinstance(filter_def, dict):
            continue
        subset_ns: dict[str, str] = {
            "tableNs": _DEFAULT_TABLE_NAMESPACE,
            "contextNs": "c0",
        }
        if not is_blended:
            subset_ns["datasetNs"] = _DEFAULT_DATASET_NAMESPACE
        resolved.append(
            {
                "filterDefinition": filter_def,
                "dataSubsetNs": subset_ns,
                "version": definition.get("version", 3),
            }
        )
    return resolved


def _resolve_component_filters(
    component: dict[str, Any],
    filter_definitions: dict[str, dict[str, Any]] | None,
    *,
    is_blended: bool = False,
) -> list[dict[str, Any]]:
    return _resolve_filter_ids(
        component.get("filters", []), filter_definitions, is_blended=is_blended
    )


def _resolve_ds_filter_overrides(
    component: dict[str, Any],
    filter_definitions: dict[str, dict[str, Any]] | None,
    *,
    is_blended: bool = False,
) -> list[dict[str, Any]]:
    return _resolve_filter_ids(
        component.get("required_filters", []),
        filter_definitions,
        is_blended=is_blended,
    )
