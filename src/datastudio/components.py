from __future__ import annotations

import html
import re
from typing import Any

from .dashboard_indexer import has_datasource
from .models import Component, ConceptField

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SCORECARD_TYPES = {
    "kpi-metric",
    "gauge-viz",
    "gs://jjbuckley-datastudio/lighthouse-gauge\xa0lhGauge",
    "google://devrel/googlecharts\xa0gauge",
}
_IGNORED_COMPONENT_TYPES = {"generic-shape", "image-component", "arrow", "button"}
_MACHINE_NAME_RE = re.compile(
    r"^(qt_|_[a-z0-9]|datastudio_|system_field|cd-[a-z0-9])", re.IGNORECASE
)


def _is_human_name(name: str) -> bool:
    return len(name) > 1 and not _MACHINE_NAME_RE.match(name)


def _component_kind(component: dict[str, Any]) -> str | None:
    raw_type = component.get("type", "")
    if raw_type == "simple-table":
        return "table"
    if raw_type in _SCORECARD_TYPES:
        return "scorecard"
    if raw_type == "simple-description":
        if not has_datasource(component):
            return None
        return "text"
    if raw_type == "dimension-filter":
        return "filter"
    if raw_type in _IGNORED_COMPONENT_TYPES:
        return None
    if not has_datasource(component):
        return None
    return "chart"


def _extract_text_value(prop: dict[str, Any]) -> str | None:
    raw = prop.get("descriptionProperty", {}).get("text")
    if not isinstance(raw, str) or not raw.strip():
        return None
    cleaned = _HTML_TAG_RE.sub(" ", html.unescape(raw))
    cleaned = cleaned.replace("\u200b", " ").replace("\ufeff", " ")
    return " ".join(cleaned.split()) or None


def _has_explicit_name(component: dict[str, Any]) -> bool:
    prop = component.get("propertyConfig", {}).get("componentProperty", {})
    for key in ("name", "label", "fixedHeaderText"):
        value = prop.get(key)
        if isinstance(value, str) and value.strip():
            return True
    concept_defs = component.get("conceptDefs", [])
    for cd in concept_defs:
        if not isinstance(cd, dict):
            continue
        dn = (
            cd.get("queryTimeTransformation", {})
            .get("displayTransformation", {})
            .get("displayName")
        )
        if isinstance(dn, str) and _is_human_name(dn):
            return True
    return False


def _get_component_position(comp: dict[str, Any]) -> tuple[int, int] | None:
    attr = comp.get("attributeConfig", {}).get("componentAttribute", {})
    top = attr.get("top")
    left = attr.get("left")
    if isinstance(top, (int, float)) and isinstance(left, (int, float)):
        return (int(top), int(left))
    return None


def _build_label_map(
    page_components: list[dict[str, Any]],
    *,
    page_title: str = "",
) -> dict[str, str]:
    texts: list[tuple[int, str, tuple[int, int] | None]] = []
    data_items: list[tuple[int, str, tuple[int, int] | None]] = []

    for i, comp in enumerate(page_components):
        raw_type = comp.get("type", "")
        cid = comp.get("componentId", "")
        pos = _get_component_position(comp)
        if raw_type == "simple-description" and not has_datasource(comp):
            text = _extract_text_value(
                comp.get("propertyConfig", {}).get("componentProperty", {})
            )
            if text and text.casefold() != page_title.casefold():
                texts.append((i, text, pos))
        elif (
            raw_type not in _IGNORED_COMPONENT_TYPES
            and raw_type != "simple-description"
        ):
            if not _has_explicit_name(comp):
                data_items.append((i, cid, pos))

    if not texts or not data_items:
        return {}

    # Use spatial matching when position data is available
    has_positions = all(t[2] is not None for t in texts) and all(
        d[2] is not None for d in data_items
    )
    if has_positions:
        return _build_label_map_spatial(texts, data_items)
    return _build_label_map_sequential(texts, data_items)


def _build_label_map_spatial(
    texts: list[tuple[int, str, tuple[int, int] | None]],
    data_items: list[tuple[int, str, tuple[int, int] | None]],
) -> dict[str, str]:
    _COLUMN_TOLERANCE = 100

    # Build candidate pairs: (score, text_index, data_cid, text_label)
    candidates: list[tuple[float, int, str, str]] = []
    for text_idx, text, text_pos in texts:
        assert text_pos is not None
        text_top, text_left = text_pos
        for _, cid, data_pos in data_items:
            assert data_pos is not None
            data_top, data_left = data_pos
            # Text must be above the data component
            if text_top >= data_top:
                continue
            v_dist = data_top - text_top
            h_dist = abs(text_left - data_left)
            # Prefer text in the same column (horizontally aligned)
            if h_dist <= _COLUMN_TOLERANCE:
                score = v_dist + h_dist * 0.1
            else:
                score = h_dist * 10 + v_dist
            candidates.append((score, text_idx, cid, text))

    # Greedy assignment: best scores first, with max distance cutoff
    _MAX_SCORE = 500
    candidates.sort()
    label_map: dict[str, str] = {}
    claimed_text: set[int] = set()
    claimed_data: set[str] = set()
    for score, text_idx, cid, text in candidates:
        if score > _MAX_SCORE:
            break
        if text_idx in claimed_text or cid in claimed_data:
            continue
        label_map[cid] = text
        claimed_text.add(text_idx)
        claimed_data.add(cid)

    return label_map


def _build_label_map_sequential(
    texts: list[tuple[int, str, tuple[int, int] | None]],
    data_items: list[tuple[int, str, tuple[int, int] | None]],
) -> dict[str, str]:
    label_map: dict[str, str] = {}
    claimed_data: set[str] = set()
    claimed_text: set[int] = set()
    for text_pos, text, _ in texts:
        best_cid = ""
        best_dist = float("inf")
        for data_pos, cid, _ in data_items:
            if cid in claimed_data or data_pos >= text_pos:
                continue
            dist = text_pos - data_pos
            if dist < best_dist:
                best_dist = dist
                best_cid = cid
        if best_cid and best_dist <= 3:
            label_map[best_cid] = text
            claimed_data.add(best_cid)
            claimed_text.add(text_pos)

    remaining_texts = [(p, t) for p, t, _ in texts if p not in claimed_text]
    remaining_data = [(p, c) for p, c, _ in data_items if c not in claimed_data]
    for text_pos, text in remaining_texts:
        best_cid = ""
        best_dist = float("inf")
        for data_pos, cid in remaining_data:
            dist = abs(data_pos - text_pos)
            if dist < best_dist:
                best_dist = dist
                best_cid = cid
        if best_cid:
            label_map[best_cid] = text
            remaining_data = [(p, c) for p, c in remaining_data if c != best_cid]

    return label_map


def _extract_labeled_concepts(
    labeled: dict[str, Any],
    concept_defs: dict[str, dict[str, Any]],
) -> list[ConceptField]:
    output: list[ConceptField] = []
    if not isinstance(labeled, dict):
        return output
    entries = labeled.get("labeledConcepts", [])
    if not isinstance(entries, list):
        return output
    for group in entries:
        names = group.get("value", {}).get("conceptNames", [])
        if not isinstance(names, list):
            continue
        for concept_name in names:
            if not concept_name:
                continue
            concept = concept_defs.get(concept_name, {})
            query_time = concept.get("queryTimeTransformation", {})
            display = query_time.get("displayTransformation", {})
            data = query_time.get("dataTransformation", {})
            output.append(
                ConceptField(
                    concept=concept_name,
                    display_name=display.get("displayName"),
                    source_field=data.get("sourceFieldName"),
                    aggregation=data.get("aggregation"),
                )
            )
    return output


def _extract_component_filters(prop: dict[str, Any]) -> list[str]:
    output: list[str] = []
    for key in ("filters", "filter"):
        value = prop.get(key)
        if isinstance(value, str) and value:
            output.append(value)
            continue
        if isinstance(value, list):
            output.extend(item for item in value if isinstance(item, str) and item)
    return sorted(set(output))


def _extract_required_filters(prop: dict[str, Any]) -> list[str]:
    value = prop.get("dsRequiredFilters", [])
    if not isinstance(value, list):
        return []
    return sorted(item for item in value if isinstance(item, str) and item)


def _component_name(
    component: dict[str, Any],
    prop: dict[str, Any],
    kind: str,
    text_value: str | None,
    dimensions: list[ConceptField],
    metrics: list[ConceptField],
    *,
    label_hint: str | None = None,
) -> str:
    for value in (prop.get("name"), prop.get("label"), prop.get("fixedHeaderText")):
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())

    for items in (dimensions, metrics):
        if items:
            first = items[0]
            if first.display_name and _is_human_name(first.display_name):
                return first.display_name
            if first.source_field and _is_human_name(first.source_field):
                return first.source_field

    if label_hint:
        return label_hint

    if kind == "text" and text_value:
        return text_value[:80]
    for items in (dimensions, metrics):
        if items and items[0].concept.strip() and _is_human_name(items[0].concept):
            return items[0].concept
    component_id = component.get("componentId")
    if isinstance(component_id, str) and component_id and _is_human_name(component_id):
        return component_id
    return f"{kind}-component"


def _collect_join_datasource_ids(join: dict[str, Any], out: list[str]) -> None:
    """Recursively collect datasource IDs from a join tree, preserving order and duplicates."""
    for side in ("left", "right"):
        node = join.get(side, {})
        nested = node.get("join")
        if isinstance(nested, dict):
            _collect_join_datasource_ids(nested, out)
        else:
            ds_id = node.get("query", {}).get("datasourceId", "")
            if ds_id:
                out.append(ds_id)


def _resolve_blend_info(
    dataset: dict[str, Any],
    data_view_resources: dict[str, dict[str, Any]] | None,
) -> tuple[list[str], dict[str, Any] | None]:
    """Extract datasource IDs and blend config from data view resources."""
    ds_type = dataset.get("datasetType")
    ds_id = dataset.get("datasetId", "")
    if ds_type != 2 or not ds_id or not data_view_resources:
        return [], None
    dvr = data_view_resources.get(ds_id, {})
    block_ds = dvr.get("blockDatasource", {})
    if not block_ds:
        return [], None
    ds_ids: list[str] = []
    for block in block_ds.get("blocks", []):
        tqbc = block.get("treeQueryBlockConfig", {})
        join = tqbc.get("join", {})
        _collect_join_datasource_ids(join, ds_ids)
    return ds_ids, {"blockDatasource": block_ds}


def extract_components(
    page_components: list[dict[str, Any]],
    *,
    scope: str,
    start_index: int = 1,
    page_title: str = "",
    data_view_resources: dict[str, dict[str, Any]] | None = None,
) -> list[Component]:
    label_map = _build_label_map(page_components, page_title=page_title)
    extracted: list[Component] = []
    for component in page_components:
        kind = _component_kind(component)
        if kind is None:
            continue

        prop = component.get("propertyConfig", {}).get("componentProperty", {})
        concept_defs = {
            item.get("name"): item
            for item in component.get("conceptDefs", [])
            if isinstance(item, dict) and item.get("name")
        }

        dimensions = _extract_labeled_concepts(prop.get("dimensions", {}), concept_defs)
        metrics = _extract_labeled_concepts(prop.get("metrics", {}), concept_defs)
        component_filters = _extract_component_filters(prop)
        required_filters = _extract_required_filters(prop)
        text_value = _extract_text_value(prop)

        component_id = component.get("componentId", "")
        raw_concept_defs = component.get("conceptDefs", [])
        if not isinstance(raw_concept_defs, list):
            raw_concept_defs = []

        dataset = prop.get("dataset", {})
        extra_ds_ids, blend_config = _resolve_blend_info(dataset, data_view_resources)
        datasource_id = component.get("datasourceId") or (
            extra_ds_ids[0] if extra_ds_ids else dataset.get("datasetId")
        )

        entry = Component(
            index=start_index + len(extracted),
            component_id=component_id,
            name=_component_name(
                component,
                prop,
                kind,
                text_value,
                dimensions,
                metrics,
                label_hint=label_map.get(component_id),
            ),
            type=kind,
            raw_type=component.get("type"),
            scope=scope,
            datasource_id=datasource_id,
            dimensions=dimensions,
            metrics=metrics,
            filters=component_filters,
            required_filters=required_filters,
            text=text_value,
            concept_defs=raw_concept_defs,
            extra_datasource_ids=extra_ds_ids,
            blend_config=blend_config,
        )
        extracted.append(entry)
    return extracted
