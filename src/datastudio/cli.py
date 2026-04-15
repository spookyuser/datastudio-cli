from __future__ import annotations

import json
from typing import Annotated, Any, Optional

import typer

from .components import extract_components
from .api_client import fetch_report_payload
from .dashboard_indexer import (
    build_dashboard_index,
    get_global_filter_components,
    get_page_components,
    has_datasource,
    refresh_dashboard_filters,
)
from .filters import (
    build_active_filter_clauses,
    coerce_active_filters,
    filter_controls_for_page,
    normalize_filter_values,
    resolve_filter_dimension,
    summarize_filters,
)
from .formatters import format_components_csv, print_data_tree, slim_components_for_json
from .models import Component
from .services import connect as connect_service
from .services import data as data_service
from .services import filters as filter_service
from .session import load_session, save_session
from .state import read_runtime_state, write_runtime_state, write_runtime_state_fresh
from .values import attach_component_values

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.command()
def connect(
    dashboard_url: Annotated[str, typer.Argument(help="Looker Studio dashboard URL")],
) -> None:
    """Connect to a Looker Studio dashboard and persist session metadata."""
    run_connect(dashboard_url)


@app.command()
def pages(
    all: Annotated[
        bool, typer.Option("--all", help="Include divider pages in the output.")
    ] = False,
) -> None:
    """List indexed pages from the persisted dashboard session."""
    run_pages(show_all=all)


@app.command()
def go(
    target: Annotated[
        str, typer.Argument(help="Page index (from 'pages') or page name")
    ],
) -> None:
    """Navigate to a data page by index or fuzzy page name."""
    run_go(target)


@app.command()
def data(
    format: Annotated[
        Optional[str],
        typer.Option(
            "--format", help="Output format (default: compact text, json: full JSON)."
        ),
    ] = None,
    component: Annotated[
        Optional[str],
        typer.Option(
            help=(
                "Component index (1-based, as shown in CLI output) or fuzzy "
                "component name/id to extract."
            ),
        ),
    ] = None,
    page: Annotated[
        Optional[str],
        typer.Option(
            help="Navigate to a page first (by index or name), then extract data."
        ),
    ] = None,
    all_pages: Annotated[
        bool,
        typer.Option("--all-pages", help="Extract data from all pages at once."),
    ] = False,
) -> None:
    """Extract structured component metadata for the active page."""
    run_data(format=format, component=component, page=page, all_pages=all_pages)


@app.command()
def filters(
    page: Annotated[
        Optional[str],
        typer.Option(help="Page index or fuzzy page name to scope filter inspection."),
    ] = None,
) -> None:
    """List available filter controls and option counts."""
    run_filters(page=page)


@app.command("filter")
def filter_cmd(
    tokens: Annotated[
        list[str],
        typer.Argument(
            help="Use 'filter <dimension> <value> [<value2> ...]' or 'filter reset [<dimension>]'."
        ),
    ],
) -> None:
    """Apply one or more values to a filter dimension, or reset filters."""
    run_filter(tokens)


def main(argv: list[str] | None = None) -> int:
    try:
        app(argv, standalone_mode=False)
        return 0
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:
        typer.echo(f"Error: {exc}", err=True)
        return 1


# ── Core logic (decoupled from typer for testability) ──


def _check(text: str) -> str:
    return typer.style("\u2713", fg=typer.colors.GREEN) + " " + text


def run_connect(dashboard_url: str) -> None:
    result = connect_service.connect_dashboard(
        dashboard_url,
        build_dashboard_index=build_dashboard_index,
        save_session=save_session,
        write_runtime_state_fresh=write_runtime_state_fresh,
    )

    parts = [f"{result.data_page_count} pages"]
    if result.global_filter_count:
        parts.append(f"{result.global_filter_count} filters")
    typer.echo(_check(typer.style(result.session.title, bold=True)))
    typer.echo(f"  {', '.join(parts)}")


def run_pages(*, show_all: bool = False) -> None:
    session = load_session()
    page_list = session.pages if show_all else _data_pages(session.pages)

    width = len(str(len(page_list)))
    for idx, page in enumerate(page_list, start=1):
        prefix = f"{idx:>{width}}."
        if page.is_divider:
            typer.echo(f"  {prefix} " + typer.style(f"{page.name} (divider)", dim=True))
        else:
            typer.echo(f"  {prefix} " + typer.style(page.name, bold=True))


def run_go(target: str) -> None:
    session = load_session()
    selected = data_service.go_to_page(
        session,
        target,
        fetch_report_payload=fetch_report_payload,
        get_page_components=get_page_components,
        has_datasource=has_datasource,
        write_runtime_state=write_runtime_state,
        wait_for_page_render_fn=_wait_for_page_render,
    )

    typer.echo(
        _check(typer.style(selected.page.name, bold=True))
        + " "
        + typer.style(f"({selected.index}/{selected.total_pages})", dim=True)
    )


def run_data(
    *,
    format: str | None = None,
    component: str | None = None,
    page: str | None = None,
    all_pages: bool = False,
) -> None:
    session = load_session()

    if all_pages:
        _run_data_all_pages(session=session, format=format, component=component)
        return

    if page is not None:
        run_go(page)

    runtime_state = read_runtime_state()
    extracted = data_service.build_data_extraction(
        session=session,
        runtime_state=runtime_state,
        component_target=component,
        fetch_report_payload=fetch_report_payload,
        get_page_components=get_page_components,
        get_global_filter_components=get_global_filter_components,
        extract_components=extract_components,
        attach_component_values=attach_component_values,
        coerce_active_filters=coerce_active_filters,
        build_active_filter_clauses=build_active_filter_clauses,
    )

    if format == "json":
        typer.echo(json.dumps(_extraction_to_json(session, extracted), indent=2))
        return

    if format == "csv":
        typer.echo(format_components_csv(extracted.components), nl=False)
        return

    typer.echo("Title: " + typer.style(extracted.active_page.name, bold=True))
    typer.echo()
    print_data_tree(extracted.components)


def _run_data_all_pages(
    *,
    session: Any,
    format: str | None = None,
    component: str | None = None,
) -> None:
    pages = _data_pages(session.pages)
    if not pages:
        raise RuntimeError(
            "No data pages found in session. Re-run 'datastudio connect'."
        )

    all_output: list[dict[str, Any]] = []
    all_csv_blocks: list[str] = []
    for pg in pages:
        write_runtime_state({"active_page_id": pg.page_id})
        _wait_for_page_render(session.report_id, pg.page_id)

        runtime_state = read_runtime_state()
        extracted = data_service.build_data_extraction(
            session=session,
            runtime_state=runtime_state,
            component_target=component,
            fetch_report_payload=fetch_report_payload,
            get_page_components=get_page_components,
            get_global_filter_components=get_global_filter_components,
            extract_components=extract_components,
            attach_component_values=attach_component_values,
            coerce_active_filters=coerce_active_filters,
            build_active_filter_clauses=build_active_filter_clauses,
        )

        if format == "json":
            all_output.append(_extraction_to_json(session, extracted))
        elif format == "csv":
            csv_block = format_components_csv(extracted.components)
            if csv_block.strip():
                all_csv_blocks.append(csv_block)
        else:
            typer.echo("Title: " + typer.style(extracted.active_page.name, bold=True))
            typer.echo()
            print_data_tree(extracted.components)
            typer.echo()

    if format == "json":
        typer.echo(json.dumps(all_output, indent=2))
    elif format == "csv":
        typer.echo("\n".join(all_csv_blocks), nl=False)


def run_filters(*, page: str | None = None) -> None:
    session = _load_session_with_filters()

    if page:
        pages = _data_pages(session.pages)
        target_page, _, _ = _resolve_page_target(pages, page)
        filter_controls = filter_controls_for_page(session.filters, target_page.page_id)
    else:
        filter_controls = list(session.filters)

    active_filters = coerce_active_filters(session.active_filters)
    summaries = summarize_filters(filter_controls, active_filters)

    # Enrich summaries with live filter option values from the API
    live_options = _fetch_live_filter_options(session)
    if live_options:
        _update_session_filter_options(session, live_options)
    for summary in summaries:
        if not summary["options"]:
            dim_key = summary["dimension_key"]
            live_vals = live_options.get(dim_key, [])
            if live_vals:
                summary["options"] = sorted(set(live_vals), key=str.casefold)
                summary["option_count"] = len(summary["options"])

    active_count = sum(1 for s in summaries if s["active_values"])
    typer.echo(
        typer.style(f"{len(summaries)} filters", bold=True)
        + f" ({active_count} active)"
    )
    for summary in summaries:
        dim = summary["dimension"]
        active_vals = summary["active_values"]
        if active_vals:
            typer.echo(
                typer.style(f"  {dim} = ", bold=True)
                + typer.style(
                    ", ".join(active_vals) + " \u2190 active", fg=typer.colors.GREEN
                )
            )
        else:
            options = summary["options"]
            if options:
                preview = ", ".join(options[:5])
                if len(options) > 5:
                    preview += f", ... ({len(options)} total)"
                typer.echo(f"  {dim} " + typer.style(f"\u2014 {preview}", dim=True))
            else:
                typer.echo(
                    f"  {dim} "
                    + typer.style(f"\u2014 {summary['option_count']} options", dim=True)
                )


def run_filter(tokens: list[str]) -> None:
    if not tokens:
        raise RuntimeError(
            "No filter arguments supplied. Use 'filter <dimension> <value> [<value2> ...]' or "
            "'filter reset [<dimension>]'."
        )
    if tokens[0].casefold() == "reset":
        _run_filter_reset(tokens[1:])
        return
    if len(tokens) < 2:
        raise RuntimeError("Filter apply requires a dimension and at least one value.")
    _run_filter_apply(tokens[0], tokens[1:])


def _extraction_to_json(session: Any, extracted: Any) -> dict[str, Any]:
    return {
        "dashboard_title": session.title,
        "page": {
            "index": extracted.active_index,
            "name": extracted.active_page.name,
        },
        "active_filters": extracted.active_filters,
        "component_count": len(extracted.components),
        "components": slim_components_for_json(extracted.components),
    }


# ── Internal helpers ──


def _commit_filter_change(
    session: Any, active_filters: dict[str, list[str]], before_staff: int | None
) -> Any:
    wait_page_id = _resolve_wait_page_id(session)
    updated = filter_service.commit_filter_change(
        session,
        active_filters=active_filters,
        refresh_dashboard_filters=refresh_dashboard_filters,
        save_session=save_session,
        write_runtime_state=write_runtime_state,
        wait_page_id=wait_page_id,
        wait_for_page_render=_wait_for_page_render,
    )

    _print_staff_delta(before_staff, updated.staff_count)
    return updated


def _print_staff_delta(before: int | None, after: int | None) -> None:
    delta = _build_staff_count_delta(before, after)
    if delta["available"]:
        sign = "+" if delta["delta"] >= 0 else ""
        typer.echo(
            f"  Staff: {delta['before']} \u2192 {delta['after']} ({sign}{delta['delta']})"
        )


def _run_filter_apply(dimension_token: str, values: list[str]) -> None:
    session = _load_session_with_filters()
    dimension, normalized_values, active_filters, before_staff = (
        filter_service.prepare_filter_apply(
            session,
            dimension_token=dimension_token,
            values=values,
            coerce_active_filters=coerce_active_filters,
            resolve_filter_dimension=resolve_filter_dimension,
            normalize_filter_values=normalize_filter_values,
        )
    )

    typer.echo(
        _check(typer.style(dimension, bold=True) + f" = {', '.join(normalized_values)}")
    )
    _commit_filter_change(session, active_filters, before_staff)


def _run_filter_reset(tokens: list[str]) -> None:
    session = _load_session_with_filters()
    reset_dimension, active_filters, before_staff = filter_service.prepare_filter_reset(
        session,
        tokens=tokens,
        coerce_active_filters=coerce_active_filters,
        resolve_filter_dimension=resolve_filter_dimension,
    )

    if reset_dimension is not None:
        typer.echo(_check(typer.style(reset_dimension, bold=True) + " reset"))
    else:
        typer.echo(_check("Filters reset"))
    _commit_filter_change(session, active_filters, before_staff)


def _data_pages(pages: list[Any]) -> list[Any]:
    return data_service.data_pages(pages)


def _resolve_page_target(pages: list[Any], target: str) -> tuple[Any, int, str]:
    return data_service.resolve_page_target(pages, target)


def _wait_for_page_render(report_id: str, page_id: str) -> dict[str, Any]:
    return data_service.wait_for_page_render(
        report_id,
        page_id,
        fetch_report_payload=fetch_report_payload,
        get_page_components=get_page_components,
        has_datasource=has_datasource,
    )


def _resolve_component_target(
    components: list[Component],
    target: str,
) -> tuple[Component, int, str]:
    return data_service.resolve_component_target(components, target)


def _load_session_with_filters() -> Any:
    return filter_service.ensure_session_filters(
        load_session=load_session,
        refresh_dashboard_filters=refresh_dashboard_filters,
        save_session=save_session,
    )


def _resolve_wait_page_id(session: Any) -> str | None:
    return filter_service.resolve_wait_page_id(
        session,
        data_pages=_data_pages,
        runtime_state=read_runtime_state(),
    )


def _build_staff_count_delta(
    before_staff_count: int | None,
    after_staff_count: int | None,
) -> dict[str, Any]:
    return filter_service.build_staff_count_delta(before_staff_count, after_staff_count)


def _update_session_filter_options(
    session: Any, live_options: dict[str, list[str]]
) -> None:
    """Persist live filter option values into the session so filter apply can validate."""
    from dataclasses import replace as _replace

    updated_filters = []
    changed = False
    for f in session.filters:
        live_vals = live_options.get(f.dimension_key, [])
        if live_vals and not f.option_values:
            merged = sorted(set(live_vals), key=str.casefold)
            updated_filters.append(_replace(f, option_values=merged))
            changed = True
        else:
            updated_filters.append(f)
    if changed:
        updated_session = _replace(session, filters=updated_filters)
        save_session(updated_session)


def _fetch_live_filter_options(session: Any) -> dict[str, list[str]]:
    """Fetch live option values for filter components from the API.

    Returns a dict mapping dimension_key (concept name) -> list of option values.
    """
    pages = _data_pages(session.pages)
    if not pages:
        return {}

    try:
        payload = fetch_report_payload(session.report_id)
    except Exception:
        return {}

    runtime_state = read_runtime_state()
    page_id = runtime_state.get("active_page_id") or pages[0].page_id

    # Collect filter components from global scope and all pages
    filter_raw: list[dict[str, Any]] = []
    filter_raw.extend(get_global_filter_components(payload))
    for page_obj in payload.get("reportConfig", {}).get("page", []):
        for comp in page_obj.get("page", {}).get("componentConfig", []):
            if isinstance(comp, dict) and comp.get("type") == "dimension-filter":
                filter_raw.append(comp)

    if not filter_raw:
        return {}

    # Deduplicate by componentId
    seen_ids: set[str] = set()
    unique_raw: list[dict[str, Any]] = []
    for comp in filter_raw:
        cid = comp.get("componentId", "")
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            unique_raw.append(comp)

    components = extract_components(unique_raw, scope="global")
    try:
        components = attach_component_values(
            report_id=session.report_id,
            page_id=page_id,
            payload=payload,
            components=components,
        )
    except Exception:
        return {}

    # Map dimension_key -> option values using session filter info
    cid_to_dim_key: dict[str, str] = {}
    for f in session.filters:
        cid_to_dim_key[f.component_id] = f.dimension_key

    options: dict[str, list[str]] = {}
    for comp in components:
        if not comp.value_data or not comp.value_data.rows:
            continue
        dim_key = cid_to_dim_key.get(comp.component_id, "")
        if not dim_key and comp.dimensions:
            dim_key = comp.dimensions[0].concept
        if not dim_key:
            continue
        vals = [
            str(row[0]) for row in comp.value_data.rows if isinstance(row, list) and row
        ]
        if vals:
            existing = options.get(dim_key, [])
            options[dim_key] = existing + [v for v in vals if v not in existing]

    return options


if __name__ == "__main__":
    raise SystemExit(main())
