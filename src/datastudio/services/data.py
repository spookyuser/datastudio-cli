from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any, Callable

from ..models import Component
from ..resolve import resolve_by_name


@dataclass(frozen=True)
class PageSelection:
    page: Any
    index: int
    total_pages: int
    matched_by: str
    render_wait: dict[str, Any]


@dataclass(frozen=True)
class DataExtractionResult:
    active_page: Any
    active_index: int
    active_filters: dict[str, list[str]]
    components: list[Component]


def _extract_data_view_resources(
    payload: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    resource = payload.get("reportConfig", {}).get("report", {}).get("resource", {})
    dvr = resource.get("dataViewResource", {})
    if isinstance(dvr, dict):
        return {
            entry["key"]: entry["value"]
            for entry in dvr.get("entry", [])
            if isinstance(entry, dict) and "key" in entry and "value" in entry
        }
    return {}


def data_pages(pages: list[Any]) -> list[Any]:
    return [page for page in pages if not page.is_divider]


def resolve_page_target(pages: list[Any], target: str) -> tuple[Any, int, str]:
    return resolve_by_name(
        pages,
        target,
        name_fn=lambda p: p.name,
        entity="page",
        hint="Run 'datastudio pages' to view available pages.",
    )


def resolve_component_target(
    components: list[Component],
    target: str,
) -> tuple[Component, int, str]:
    return resolve_by_name(
        components,
        target,
        name_fn=lambda c: c.name,
        alt_names_fn=lambda c: [c.component_id] if c.component_id else [],
        entity="component",
    )


def wait_for_page_render(
    report_id: str,
    page_id: str,
    *,
    fetch_report_payload: Callable[[str], dict[str, Any]],
    get_page_components: Callable[[dict[str, Any], str], list[dict[str, Any]] | None],
    has_datasource: Callable[[dict[str, Any]], bool],
    max_attempts: int = 5,
    poll_interval_seconds: float = 0.35,
) -> dict[str, Any]:
    start = time.monotonic()
    attempts = 0
    ready = False
    while attempts < max_attempts:
        attempts += 1
        payload = fetch_report_payload(report_id)
        page_config = get_page_components(payload, page_id)
        if page_config and any(has_datasource(component) for component in page_config):
            ready = True
            break
        time.sleep(poll_interval_seconds)
    elapsed_ms = int((time.monotonic() - start) * 1000)
    return {
        "ready": ready,
        "attempts": attempts,
        "elapsed_ms": elapsed_ms,
    }


def go_to_page(
    session: Any,
    target: str,
    *,
    fetch_report_payload: Callable[[str], dict[str, Any]],
    get_page_components: Callable[[dict[str, Any], str], list[dict[str, Any]] | None],
    has_datasource: Callable[[dict[str, Any]], bool],
    write_runtime_state: Callable[[dict[str, Any]], Any],
    wait_for_page_render_fn: Callable[[str, str], dict[str, Any]] | None = None,
) -> PageSelection:
    pages = data_pages(session.pages)
    if not pages:
        raise RuntimeError(
            "No data pages found in session. Re-run 'datastudio connect'."
        )

    page, index, matched_by = resolve_page_target(pages, target)
    if wait_for_page_render_fn is not None:
        render_wait = wait_for_page_render_fn(session.report_id, page.page_id)
    else:
        render_wait = wait_for_page_render(
            session.report_id,
            page.page_id,
            fetch_report_payload=fetch_report_payload,
            get_page_components=get_page_components,
            has_datasource=has_datasource,
        )
    write_runtime_state({"active_page_id": page.page_id})
    return PageSelection(
        page=page,
        index=index,
        total_pages=len(pages),
        matched_by=matched_by,
        render_wait=render_wait,
    )


def resolve_active_page(pages: list[Any], active_page_id: Any) -> tuple[Any, int]:
    active_page = None
    active_index = 0
    for idx, page in enumerate(pages, start=1):
        if page.page_id == active_page_id:
            active_page = page
            active_index = idx
            break
    if active_page is None:
        active_page = pages[0]
        active_index = 1
    return active_page, active_index


def build_data_extraction(
    *,
    session: Any,
    runtime_state: dict[str, Any],
    component_target: str | None,
    fetch_report_payload: Callable[[str], dict[str, Any]],
    get_page_components: Callable[[dict[str, Any], str], list[dict[str, Any]] | None],
    get_global_filter_components: Callable[[dict[str, Any]], list[dict[str, Any]]],
    extract_components: Callable[..., list[Component]],
    attach_component_values: Callable[..., list[Component]],
    coerce_active_filters: Callable[[Any], dict[str, list[str]]],
    build_active_filter_clauses: Callable[..., list[dict[str, Any]]] | None = None,
) -> DataExtractionResult:
    pages = data_pages(session.pages)
    if not pages:
        raise RuntimeError(
            "No data pages found in session. Re-run 'datastudio connect'."
        )

    active_page_id = runtime_state.get("active_page_id")
    active_page, active_index = resolve_active_page(pages, active_page_id)

    payload = fetch_report_payload(session.report_id)
    page_components = get_page_components(payload, active_page.page_id)
    if page_components is None:
        raise RuntimeError(
            f"Active page '{active_page.name}' is not available in report metadata."
        )

    data_view_resources = _extract_data_view_resources(payload)
    components = extract_components(
        page_components,
        scope="page",
        page_title=active_page.name,
        data_view_resources=data_view_resources,
    )
    components.extend(
        extract_components(
            get_global_filter_components(payload),
            scope="global",
            start_index=len(components) + 1,
        )
    )

    if component_target:
        selected, _, _ = resolve_component_target(components, component_target)
        components = [selected]

    active_filters = coerce_active_filters(runtime_state.get("active_filters"))
    active_clauses: list[dict[str, Any]] = []
    if build_active_filter_clauses is not None and active_filters:
        session_filters = getattr(session, "filters", None) or []
        active_clauses = build_active_filter_clauses(active_filters, session_filters)

    components = attach_component_values(
        report_id=session.report_id,
        page_id=active_page.page_id,
        payload=payload,
        components=components,
        active_filter_clauses=active_clauses or None,
    )

    return DataExtractionResult(
        active_page=active_page,
        active_index=active_index,
        active_filters=active_filters,
        components=components,
    )
