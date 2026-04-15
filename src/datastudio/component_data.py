from __future__ import annotations

import time
from typing import Any, Callable

from .api_client import fetch_component_payload
from .request_builder import build_component_request_body, component_id
from .result_parser import normalize_component_result_payload


# Transient server-side errors worth retrying. PREFETCH_VALIDATION surfaces
# right after a filter change while the backend revalidates the query cache.
_TRANSIENT_ERROR_MARKERS = ("PREFETCH_VALIDATION",)
_RETRY_DELAYS_SECONDS = (0.5, 1.0, 2.0, 4.0)


def _is_transient_error(message: str) -> bool:
    return any(marker in message for marker in _TRANSIENT_ERROR_MARKERS)


def extract_filter_definitions(
    report_payload: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    report = report_payload.get("reportConfig", {}).get("report", {})
    resource = report.get("resource", {})
    entries = resource.get("filter", {}).get("entry", [])
    return {
        entry["key"]: entry["value"]
        for entry in entries
        if isinstance(entry, dict) and "key" in entry and "value" in entry
    }


def fetch_component_result_data(
    report_id: str,
    page_id: str,
    components: list[dict[str, Any]],
    *,
    filter_definitions: dict[str, dict[str, Any]] | None = None,
    active_filter_clauses: list[dict[str, Any]] | None = None,
    fetch_payload: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    fetch_fn = fetch_payload or _fetch_component_result_payload
    output: list[dict[str, Any]] = []

    for component in components:
        comp_id = component_id(component) or "unknown-component"
        item: dict[str, Any] = {
            "component_id": comp_id,
            "columns": [],
            "rows": [],
            "row_count": 0,
        }

        last_error: str | None = None
        for attempt in range(len(_RETRY_DELAYS_SECONDS) + 1):
            try:
                if fetch_fn is _fetch_component_result_payload:
                    payload = fetch_fn(
                        report_id,
                        page_id,
                        component,
                        filter_definitions=filter_definitions,
                        active_filter_clauses=active_filter_clauses,
                    )
                else:
                    payload = fetch_fn(report_id, page_id, component)
                item.update(normalize_component_result_payload(payload))
                last_error = None
                break
            except Exception as exc:
                last_error = str(exc)
                if attempt >= len(_RETRY_DELAYS_SECONDS) or not _is_transient_error(
                    last_error
                ):
                    break
                sleep(_RETRY_DELAYS_SECONDS[attempt])

        if last_error is not None:
            item["error"] = last_error

        output.append(item)

    return output


def _fetch_component_result_payload(
    report_id: str,
    page_id: str,
    component: dict[str, Any],
    *,
    filter_definitions: dict[str, dict[str, Any]] | None = None,
    active_filter_clauses: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    comp_id = component_id(component)
    request_body = build_component_request_body(
        report_id=report_id,
        page_id=page_id,
        component=component,
        filter_definitions=filter_definitions,
        active_filter_clauses=active_filter_clauses,
    )
    return fetch_component_payload(component_id=comp_id, request_body=request_body)
