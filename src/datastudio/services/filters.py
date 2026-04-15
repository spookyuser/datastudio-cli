from __future__ import annotations

from dataclasses import replace
from typing import Any, Callable


def ensure_session_filters(
    *,
    load_session: Callable[[], Any],
    refresh_dashboard_filters: Callable[[Any], Any],
    save_session: Callable[[Any], Any],
) -> Any:
    session = load_session()
    if not getattr(session, "filters", None):
        session = refresh_dashboard_filters(session)
        save_session(session)
    return session


def build_staff_count_delta(
    before_staff_count: int | None,
    after_staff_count: int | None,
) -> dict[str, Any]:
    if isinstance(before_staff_count, int) and isinstance(after_staff_count, int):
        return {
            "available": True,
            "before": before_staff_count,
            "after": after_staff_count,
            "delta": after_staff_count - before_staff_count,
        }
    return {
        "available": False,
        "before": before_staff_count,
        "after": after_staff_count,
        "delta": None,
    }


def resolve_wait_page_id(
    session: Any,
    *,
    data_pages: Callable[[list[Any]], list[Any]],
    runtime_state: dict[str, Any],
) -> str | None:
    valid_pages = data_pages(session.pages)
    if not valid_pages:
        return None

    active_page_id = runtime_state.get("active_page_id")
    if isinstance(active_page_id, str) and active_page_id in {
        page.page_id for page in valid_pages
    }:
        return active_page_id
    return valid_pages[0].page_id


def prepare_filter_apply(
    session: Any,
    *,
    dimension_token: str,
    values: list[str],
    coerce_active_filters: Callable[[Any], dict[str, list[str]]],
    resolve_filter_dimension: Callable[[list[Any], str], str],
    normalize_filter_values: Callable[[list[str], list[str]], list[str]],
) -> tuple[str, list[str], dict[str, list[str]], int | None]:
    active_filters = coerce_active_filters(session.active_filters)
    dimension = resolve_filter_dimension(session.filters, dimension_token)

    allowed_values = sorted(
        {
            option
            for item in session.filters
            if item.dimension == dimension
            for option in item.option_values
        },
        key=str.casefold,
    )
    normalized_values = normalize_filter_values(values, allowed_values)

    active_filters[dimension] = normalized_values
    return dimension, normalized_values, active_filters, session.staff_count


def prepare_filter_reset(
    session: Any,
    *,
    tokens: list[str],
    coerce_active_filters: Callable[[Any], dict[str, list[str]]],
    resolve_filter_dimension: Callable[[list[Any], str], str],
) -> tuple[str | None, dict[str, list[str]], int | None]:
    if len(tokens) > 1:
        raise RuntimeError(
            "Filter reset accepts at most one dimension: 'filter reset [<dimension>]'."
        )

    active_filters = coerce_active_filters(session.active_filters)
    before_staff = session.staff_count

    if tokens:
        dimension = resolve_filter_dimension(session.filters, tokens[0])
        active_filters.pop(dimension, None)
        return dimension, active_filters, before_staff

    return None, {}, before_staff


def commit_filter_change(
    session: Any,
    *,
    active_filters: dict[str, list[str]],
    refresh_dashboard_filters: Callable[[Any], Any],
    save_session: Callable[[Any], Any],
    write_runtime_state: Callable[[dict[str, Any]], Any],
    wait_page_id: str | None,
    wait_for_page_render: Callable[[str, str], Any],
) -> Any:
    session = replace(session, active_filters=active_filters)
    session = refresh_dashboard_filters(session)
    save_session(session)
    write_runtime_state({"active_filters": session.active_filters})

    if wait_page_id:
        wait_for_page_render(session.report_id, wait_page_id)

    return session
