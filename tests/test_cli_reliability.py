from __future__ import annotations

from dataclasses import replace
import json
from typing import Any

import pytest

from datastudio import cli
from datastudio import values as values_mod
from datastudio.dashboard_indexer import IndexedDashboard, IndexedFilter, IndexedPage


def _make_page(*, page_id: str, name: str, is_divider: bool) -> IndexedPage:
    return IndexedPage(
        page_id=page_id,
        name=name,
        is_divider=is_divider,
        datasource_component_count=0 if is_divider else 2,
        source_position=1,
    )


def _make_filter(
    *,
    component_id: str,
    dimension_key: str,
    dimension: str,
    option_values: list[str],
    source_field: str = "",
) -> IndexedFilter:
    return IndexedFilter(
        component_id=component_id,
        dimension_key=dimension_key,
        dimension=dimension,
        source_field=source_field,
        scope="global",
        page_id=None,
        page_name=None,
        multi_select=True,
        option_values=option_values,
    )


def _sample_session(
    *,
    active_filters: dict[str, list[str]] | None = None,
) -> IndexedDashboard:
    return IndexedDashboard(
        session_id="ls_test",
        connected_at="2026-01-01T00:00:00+00:00",
        dashboard_url="https://example.com/reporting/12345678-1234-1234-1234-123456789abc",
        report_id="12345678-1234-1234-1234-123456789abc",
        title="Test Dashboard",
        pages=[
            _make_page(page_id="p-divider", name="Section Header", is_divider=True),
            _make_page(page_id="p-overview", name="Overview", is_divider=False),
            _make_page(
                page_id="p-substantial", name="Substantial Issues", is_divider=False
            ),
        ],
        filters=[
            _make_filter(
                component_id="cd-bullied",
                dimension_key="qt_bullied",
                dimension="Bullied",
                option_values=["Yes", "No"],
            )
        ],
        active_filters=active_filters or {},
        staff_count=100,
    )


def _sample_report_payload(*, page_id: str = "p-overview") -> dict[str, Any]:
    return {
        "reportConfig": {
            "page": [
                {
                    "pageId": page_id,
                    "page": {
                        "componentConfig": [
                            {
                                "componentId": "cmp-chart-1",
                                "type": "bar-chart",
                                "datasourceId": "ds-staff",
                                "propertyConfig": {
                                    "componentProperty": {
                                        "name": "Staff by Department",
                                        "dimensions": {
                                            "labeledConcepts": [
                                                {"value": {"conceptNames": ["qt_dept"]}}
                                            ]
                                        },
                                        "metrics": {
                                            "labeledConcepts": [
                                                {
                                                    "value": {
                                                        "conceptNames": ["qt_staff"]
                                                    }
                                                }
                                            ]
                                        },
                                    }
                                },
                                "conceptDefs": [
                                    {
                                        "name": "qt_dept",
                                        "queryTimeTransformation": {
                                            "displayTransformation": {
                                                "displayName": "Department"
                                            },
                                            "dataTransformation": {
                                                "sourceFieldName": "Department"
                                            },
                                        },
                                    },
                                    {
                                        "name": "qt_staff",
                                        "queryTimeTransformation": {
                                            "displayTransformation": {
                                                "displayName": "Number of Staff"
                                            },
                                            "dataTransformation": {
                                                "sourceFieldName": "Staff"
                                            },
                                        },
                                    },
                                ],
                            }
                        ]
                    },
                }
            ],
            "report": {
                "componentConfig": [
                    {
                        "componentId": "cmp-filter-1",
                        "type": "dimension-filter",
                        "propertyConfig": {"componentProperty": {"name": "Bullied"}},
                    }
                ]
            },
        }
    }


def test_run_connect_persists_session_and_emits_compact_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    expected_session = _sample_session()
    captured: dict[str, IndexedDashboard] = {}

    def build_dashboard_index(url: str, session_id: str) -> IndexedDashboard:
        assert url.endswith("/reporting/12345678-1234-1234-1234-123456789abc")
        assert session_id.startswith("ls_")
        return replace(expected_session, session_id=session_id)

    monkeypatch.setattr(cli, "build_dashboard_index", build_dashboard_index)
    monkeypatch.setattr(
        cli, "save_session", lambda session: captured.setdefault("session", session)
    )

    cli.run_connect(
        "https://example.com/reporting/12345678-1234-1234-1234-123456789abc"
    )

    output = capsys.readouterr().out
    lines = output.strip().splitlines()
    assert lines[0] == "\u2713 Test Dashboard"
    assert "2 pages" in lines[1]
    assert "1 filters" in lines[1]
    assert captured["session"].session_id.startswith("ls_")


def test_run_pages_hides_dividers_by_default(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "load_session", lambda: _sample_session())

    cli.run_pages(show_all=False)
    output = capsys.readouterr().out
    lines = [line.strip() for line in output.strip().splitlines()]
    assert lines == ["1. Overview", "2. Substantial Issues"]

    cli.run_pages(show_all=True)
    output_all = capsys.readouterr().out
    lines_all = [line.strip() for line in output_all.strip().splitlines()]
    assert len(lines_all) == 3
    assert "Section Header" in lines_all[0]
    assert "(divider)" in lines_all[0]


def test_run_go_sets_active_page_and_emits_compact_text(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    updates: list[dict[str, Any]] = []
    monkeypatch.setattr(cli, "load_session", lambda: _sample_session())
    monkeypatch.setattr(
        cli,
        "_wait_for_page_render",
        lambda report_id, page_id: {"ready": True, "attempts": 1, "elapsed_ms": 5},
    )
    monkeypatch.setattr(
        cli, "write_runtime_state", lambda update: updates.append(update)
    )

    cli.run_go("Substantial Issues")
    output = capsys.readouterr().out.strip()
    assert output == "\u2713 Substantial Issues (2/2)"
    assert updates == [{"active_page_id": "p-substantial"}]


def test_run_go_rejects_unknown_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_session", lambda: _sample_session())
    with pytest.raises(RuntimeError, match="No page matched 'missing page'"):
        cli.run_go("missing page")


def _setup_data_monkeypatches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "load_session", lambda: _sample_session())
    monkeypatch.setattr(
        cli,
        "read_runtime_state",
        lambda: {
            "active_page_id": "p-overview",
            "active_filters": {"Bullied": ["Yes"]},
        },
    )
    monkeypatch.setattr(
        cli, "fetch_report_payload", lambda report_id: _sample_report_payload()
    )
    monkeypatch.setattr(
        values_mod,
        "_fetch_component_value_map",
        lambda **kwargs: {
            "cmp-chart-1": {
                "columns": ["Bullied", "Percent"],
                "rows": [["Yes", 34.6], ["No", 65.4]],
                "row_count": 2,
            },
            "cmp-filter-1": {
                "columns": [],
                "rows": [],
                "row_count": 0,
                "error": "unsupported component type",
            },
        },
    )


def test_run_data_json_emits_slim_shape(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _setup_data_monkeypatches(monkeypatch)

    cli.run_data(format="json", component=None)
    payload = json.loads(capsys.readouterr().out)
    assert payload["page"]["name"] == "Overview"
    assert "page_id" not in payload["page"]
    assert "session_id" not in payload
    assert payload["active_filters"] == {"Bullied": ["Yes"]}
    assert payload["component_count"] == 2
    assert [component["type"] for component in payload["components"]] == [
        "chart",
        "filter",
    ]

    first = payload["components"][0]
    assert first["component_id"] == "cmp-chart-1"
    assert first["raw_type"] == "bar-chart"
    assert "datasource_id" not in first
    assert "filters" not in first
    assert "required_filters" not in first
    assert first["dimensions"] == ["Department"]
    assert first["metrics"] == ["Number of Staff"]
    first_value_data = first["value_data"]
    assert first_value_data["columns"] == ["Bullied", "Percent"]
    assert first_value_data["rows"][0] == ["Yes", 34.6]
    assert first_value_data["row_count"] == 2
    assert "error" not in first_value_data

    second_value_data = payload["components"][1]["value_data"]
    assert second_value_data["columns"] == []
    assert second_value_data["rows"] == []
    assert second_value_data["row_count"] == 0
    assert second_value_data["error"] == "unsupported component type"


def test_run_data_json_component_selection(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _setup_data_monkeypatches(monkeypatch)

    cli.run_data(format="json", component="1")
    selected_payload = json.loads(capsys.readouterr().out)
    assert selected_payload["component_count"] == 1
    assert selected_payload["components"][0]["name"] == "Staff by Department"
    assert selected_payload["components"][0]["value_data"]["columns"] == [
        "Bullied",
        "Percent",
    ]
    assert selected_payload["components"][0]["value_data"]["row_count"] == 2


def test_run_data_compact_text_output(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _setup_data_monkeypatches(monkeypatch)

    cli.run_data(format=None, component=None)
    output = capsys.readouterr().out
    lines = output.strip().splitlines()
    assert "Overview" in lines[0]
    assert any("Components" in line for line in lines)
    chart_line = next(line for line in lines if "Staff by Department" in line)
    assert "[chart]" in chart_line
    assert "2 rows" in chart_line
    # tabular output: header row, separator, then data rows
    chart_idx = lines.index(chart_line)
    table_lines = lines[chart_idx + 1 :]
    assert any("Bullied" in l and "Percent" in l for l in table_lines)  # column header
    assert any("Yes" in l and "34.6" in l for l in table_lines)  # data row
    assert any("Filters" in line for line in lines)
    assert any("error:" in line for line in lines)


def test_run_data_fails_when_active_page_is_missing_from_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cli, "load_session", lambda: _sample_session())
    monkeypatch.setattr(
        cli, "read_runtime_state", lambda: {"active_page_id": "p-overview"}
    )
    monkeypatch.setattr(
        cli,
        "fetch_report_payload",
        lambda report_id: _sample_report_payload(page_id="p-different"),
    )

    with pytest.raises(RuntimeError, match="Active page 'Overview' is not available"):
        cli.run_data(format="json", component=None)


def test_filter_flow_covers_filters_apply_and_reset(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    state = {"session": _sample_session(active_filters={"Bullied": ["Yes"]})}

    def load_session_with_filters() -> IndexedDashboard:
        return state["session"]

    def save_session(session: IndexedDashboard) -> None:
        state["session"] = session

    def refresh_dashboard_filters(session: IndexedDashboard) -> IndexedDashboard:
        staff_count = 80 if session.active_filters else 100
        return replace(session, staff_count=staff_count)

    monkeypatch.setattr(cli, "_load_session_with_filters", load_session_with_filters)
    monkeypatch.setattr(cli, "save_session", save_session)
    monkeypatch.setattr(cli, "refresh_dashboard_filters", refresh_dashboard_filters)
    monkeypatch.setattr(cli, "_resolve_wait_page_id", lambda session: "p-overview")
    monkeypatch.setattr(
        cli,
        "_wait_for_page_render",
        lambda report_id, page_id: {"ready": True, "attempts": 1, "elapsed_ms": 3},
    )
    monkeypatch.setattr(cli, "write_runtime_state", lambda update: None)

    cli.run_filters(page=None)
    filters_output = capsys.readouterr().out
    assert "1 filters (1 active)" in filters_output
    assert "Bullied = Yes" in filters_output
    assert "\u2190 active" in filters_output

    cli.run_filter(["Bullied", "Yes", "No"])
    apply_output = capsys.readouterr().out
    assert "\u2713 Bullied = Yes, No" in apply_output
    assert "Staff:" in apply_output

    cli.run_filter(["reset"])
    reset_output = capsys.readouterr().out
    assert "\u2713 Filters reset" in reset_output
    assert "Staff:" in reset_output


def test_run_filter_requires_dimension_and_value() -> None:
    with pytest.raises(
        RuntimeError, match="Filter apply requires a dimension and at least one value"
    ):
        cli.run_filter(["Bullied"])
