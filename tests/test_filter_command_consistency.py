from __future__ import annotations

import pytest

from datastudio import cli
from datastudio.dashboard_indexer import IndexedDashboard, IndexedFilter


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


def _make_session(
    *,
    filters: list[IndexedFilter],
    active_filters: dict[str, list[str]] | None = None,
) -> IndexedDashboard:
    return IndexedDashboard(
        session_id="ls_test",
        connected_at="2026-01-01T00:00:00+00:00",
        dashboard_url="https://example.com/reporting/12345678-1234-1234-1234-123456789abc",
        report_id="12345678-1234-1234-1234-123456789abc",
        title="Test Dashboard",
        pages=[],
        filters=filters,
        active_filters=active_filters or {},
        staff_count=100,
    )


def _patch_filter_runtime(
    monkeypatch: pytest.MonkeyPatch,
    session: IndexedDashboard,
) -> dict[str, IndexedDashboard]:
    state = {"session": session}

    def load_session() -> IndexedDashboard:
        return state["session"]

    def save_session(saved: IndexedDashboard) -> None:
        state["session"] = saved

    monkeypatch.setattr(cli, "_load_session_with_filters", load_session)
    monkeypatch.setattr(cli, "refresh_dashboard_filters", lambda current: current)
    monkeypatch.setattr(cli, "save_session", save_session)
    monkeypatch.setattr(cli, "write_runtime_state", lambda update: None)
    monkeypatch.setattr(cli, "_resolve_wait_page_id", lambda current: None)
    return state


def test_run_filters_reports_only_discoverable_dimensions(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    filters = [
        _make_filter(
            component_id="cd-bullied",
            dimension_key="qt_bullied",
            dimension="Bullied",
            option_values=["Yes", "No"],
        ),
        _make_filter(
            component_id="cd-occ-level",
            dimension_key="qt_occ",
            dimension="Occupational Level",
            option_values=[],
        ),
    ]
    session = _make_session(filters=filters)
    monkeypatch.setattr(cli, "_load_session_with_filters", lambda: session)

    cli.run_filters(page=None)
    output = capsys.readouterr().out
    assert "2 filters (0 active)" in output
    assert "Bullied" in output
    assert "Occupational Level" in output


def test_filter_apply_rejects_undiscoverable_dimension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _make_session(
        filters=[
            _make_filter(
                component_id="cd-bullied",
                dimension_key="qt_bullied",
                dimension="Bullied",
                option_values=["Yes", "No"],
            )
        ]
    )
    _patch_filter_runtime(monkeypatch, session)

    with pytest.raises(RuntimeError, match="Unknown filter dimension 'Contract Hire'"):
        cli._run_filter_apply("Contract Hire", ["Expat"])


def test_filter_reset_rejects_undiscoverable_dimension(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = _make_session(
        filters=[
            _make_filter(
                component_id="cd-bullied",
                dimension_key="qt_bullied",
                dimension="Bullied",
                option_values=["Yes", "No"],
            )
        ],
        active_filters={"Bullied": ["Yes"]},
    )
    _patch_filter_runtime(monkeypatch, session)

    with pytest.raises(RuntimeError, match="Unknown filter dimension 'Contract Hire'"):
        cli._run_filter_reset(["Contract Hire"])


def test_filter_apply_and_reset_share_dimension_resolution(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    session = _make_session(
        filters=[
            _make_filter(
                component_id="cd-bullied",
                dimension_key="qt_bullied",
                dimension="Bullied",
                option_values=["Yes", "No"],
            )
        ]
    )
    state = _patch_filter_runtime(monkeypatch, session)

    cli._run_filter_apply("Bullied", ["Yes", "No"])
    apply_output = capsys.readouterr().out
    assert "\u2713 Bullied = Yes, No" in apply_output
    assert state["session"].active_filters == {"Bullied": ["Yes", "No"]}

    cli._run_filter_reset(["Bullied"])
    reset_output = capsys.readouterr().out
    assert "\u2713 Bullied reset" in reset_output
    assert state["session"].active_filters == {}
