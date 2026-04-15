from __future__ import annotations

import csv
import io
from typing import Any

import typer

from .components import _is_human_name
from .models import Component, ConceptField


def _best_concept_label(field: ConceptField) -> str:
    if field.display_name and _is_human_name(field.display_name):
        return field.display_name
    if field.source_field and _is_human_name(field.source_field):
        return field.source_field
    return field.concept or ""


def slim_components_for_json(components: list[Component]) -> list[dict[str, Any]]:
    slimmed: list[dict[str, Any]] = []
    for comp in components:
        entry: dict[str, Any] = {
            "index": comp.index,
            "component_id": comp.component_id,
            "name": comp.name,
            "type": comp.type,
            "raw_type": comp.raw_type,
            "scope": comp.scope,
            "dimensions": [_best_concept_label(f) for f in comp.dimensions],
            "metrics": [_best_concept_label(f) for f in comp.metrics],
        }
        if comp.text:
            entry["text"] = comp.text
        if comp.value_data is not None:
            vd: dict[str, Any] = {
                "columns": comp.value_data.columns,
                "rows": comp.value_data.rows,
                "row_count": comp.value_data.row_count,
            }
            if comp.value_data.error:
                vd["error"] = comp.value_data.error
            if (
                comp.type in ("table", "chart")
                and len(comp.value_data.rows) < comp.value_data.row_count
            ):
                vd["truncated"] = True
            entry["value_data"] = vd
        slimmed.append(entry)
    return slimmed


def format_components_csv(components: list[Component]) -> str:
    output = io.StringIO()
    writer = csv.writer(output)
    first = True
    for comp in components:
        if comp.type == "filter":
            continue
        if not first:
            writer.writerow([])
        first = False
        vd = comp.value_data
        if vd is None or not vd.rows:
            writer.writerow([f"# {comp.name} ({comp.type}): no data"])
            continue
        writer.writerow([f"# {comp.name} ({comp.type})"])
        if vd.columns:
            writer.writerow(vd.columns)
        for row in vd.rows:
            writer.writerow(row)
    return output.getvalue()


def _fmt_table(columns: list[str], rows: list[Any]) -> list[str]:
    """Format columns + rows as an aligned plaintext table."""
    display_rows = rows
    str_rows = []
    for row in display_rows:
        if isinstance(row, list):
            str_rows.append([str(v) for v in row])
        else:
            str_rows.append([str(row)])

    col_widths = [len(c) for c in columns]
    for row in str_rows:
        for i, val in enumerate(row):
            if i < len(col_widths):
                col_widths[i] = max(col_widths[i], len(val))

    header = "  ".join(c.ljust(col_widths[i]) for i, c in enumerate(columns))
    sep = "  ".join("-" * w for w in col_widths)
    lines = [header, sep]
    for row in str_rows:
        line = "  ".join(
            row[i].ljust(col_widths[i]) if i < len(row) else " " * col_widths[i]
            for i in range(len(columns))
        )
        lines.append(line)
    return lines


def print_data_tree(components: list[Component]) -> None:
    data_comps = [c for c in components if c.type != "filter"]
    filter_comps = [c for c in components if c.type == "filter"]

    if data_comps:
        typer.echo(typer.style("Components", bold=True))
        for i, comp in enumerate(data_comps):
            _print_component(comp)
            if i < len(data_comps) - 1:
                typer.echo()

    if filter_comps:
        if data_comps:
            typer.echo()
        typer.echo(
            typer.style("Filters", bold=True)
            + typer.style(f" ({len(filter_comps)})", dim=True)
        )
        for idx, comp in enumerate(filter_comps, start=1):
            _print_filter(comp, idx)


def _print_filter(comp: Component, ref: int) -> None:
    vd = _value_data_to_dict(comp)
    error = vd.get("error")
    ref_label = typer.style(f"[{ref}]", bold=True)
    if error:
        typer.echo(
            f"  {ref_label} " + typer.style(f"(error: {error})", fg=typer.colors.RED)
        )
        return
    rows = vd.get("rows", [])
    options = [str(row[0]) for row in rows if isinstance(row, list) and row]
    if options:
        typer.echo(f"  {ref_label} " + typer.style(" · ".join(options), dim=True))
    else:
        typer.echo(f"  {ref_label} " + typer.style("(no options)", dim=True))


def _comp_header(name: str, kind: str, suffix: str = "") -> str:
    result = f"  - {name} [{kind}]"
    if suffix:
        result += f" {suffix}"
    return result


def _print_component(comp: Component) -> None:
    name = comp.name
    kind = comp.type
    vd = _value_data_to_dict(comp)
    error = vd.get("error")

    if error:
        typer.echo(_comp_header(name, kind))
        typer.secho(f"     error: {error}", fg=typer.colors.RED)
        return

    if kind == "text":
        text = comp.text or ""
        typer.echo(_comp_header(name, kind))
        if text:
            display = text[:80] + ("..." if len(text) > 80 else "")
            typer.echo(f"     {display}")
        else:
            typer.secho("     (no data)", dim=True)
        return

    if kind == "scorecard":
        rows = vd.get("rows", [])
        if rows and rows[0]:
            value = rows[0][-1] if isinstance(rows[0], list) else rows[0]
            typer.echo(_comp_header(name, kind, f"= {value}"))
        else:
            typer.echo(_comp_header(name, kind))
            typer.secho("     (no data)", dim=True)
        return

    row_count = vd.get("row_count", 0)
    rows = vd.get("rows", [])
    columns = vd.get("columns", [])

    typer.echo(_comp_header(name, kind, f"{row_count} rows"))

    if not rows:
        if row_count == 0:
            typer.secho("     (no data)", dim=True)
        return

    if columns:
        for line in _fmt_table(columns, rows):
            typer.echo(f"     {line}")


def _value_data_to_dict(comp: Component) -> dict[str, Any]:
    if comp.value_data is None:
        return {"columns": [], "rows": [], "row_count": 0}
    result: dict[str, Any] = {
        "columns": comp.value_data.columns,
        "rows": comp.value_data.rows,
        "row_count": comp.value_data.row_count,
    }
    if comp.value_data.error:
        result["error"] = comp.value_data.error
    return result
