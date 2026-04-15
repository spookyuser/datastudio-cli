"""Canvas filter shape must match the payload the Looker Studio web UI emits.

Ground truth captured from the public sample dashboard via Playwright:
clicking an Include-mode filter chip and selecting one value produces a
`filters` array entry with `isCanvasFilter: true` and a simple
filterExpression (no OR wrapper, no numberValues key, no aggregation key
inside queryTimeTransformation.dataTransformation).
"""

from __future__ import annotations

from datastudio.dashboard_indexer import IndexedFilter
from datastudio.filters import build_active_filter_clauses
from datastudio.request_builder import build_component_request_body


def _control(
    *,
    dimension: str,
    dimension_key: str,
    source_field: str,
) -> IndexedFilter:
    return IndexedFilter(
        component_id="cd-filter",
        dimension_key=dimension_key,
        dimension=dimension,
        source_field=source_field,
        scope="global",
        page_id=None,
        page_name=None,
        multi_select=True,
        option_values=[],
    )


def test_canvas_filter_clause_matches_live_ui_payload():
    control = _control(
        dimension="Contract Hire",
        dimension_key="qt_g8anvu210d",
        source_field="_227097922_",
    )
    clauses = build_active_filter_clauses(
        {"Contract Hire": ["Local"]},
        [control],
    )

    expected = {
        "filterDefinition": {
            "filterExpression": {
                "include": True,
                "conceptType": 0,
                "concept": {
                    "name": "qt_g8anvu210d",
                    "ns": "t0",
                },
                "queryTimeTransformation": {
                    "dataTransformation": {
                        "sourceFieldName": "_227097922_",
                    }
                },
                "filterConditionType": "IN",
                "stringValues": ["Local"],
            }
        },
        "dataSubsetNs": {
            "datasetNs": "d0",
            "tableNs": "t0",
            "contextNs": "c0",
        },
        "version": 3,
        "isCanvasFilter": True,
    }
    assert clauses == [expected]


def test_canvas_filter_has_no_numberValues_key():
    control = _control(
        dimension="Department",
        dimension_key="qt_gd7mvu210d",
        source_field="_n1453318286_",
    )
    clauses = build_active_filter_clauses(
        {"Department": ["Finance and Accounting"]},
        [control],
    )
    expr = clauses[0]["filterDefinition"]["filterExpression"]
    assert "numberValues" not in expr
    transformation = expr["queryTimeTransformation"]["dataTransformation"]
    assert "aggregation" not in transformation


def test_multi_value_filter_uses_IN():
    control = _control(
        dimension="Bullied",
        dimension_key="qt_bullied",
        source_field="_bullied_",
    )
    clauses = build_active_filter_clauses(
        {"Bullied": ["Yes", "No"]},
        [control],
    )
    expr = clauses[0]["filterDefinition"]["filterExpression"]
    assert expr["filterConditionType"] == "IN"
    assert expr["stringValues"] == ["Yes", "No"]


def test_canvas_filter_routes_to_filters_array_not_overrides():
    component = {
        "component_id": "cd-test",
        "datasource_id": "ds-test",
        "type": "kpi-metric",
        "raw_type": "kpi-metric",
        "dimensions": [],
        "metrics": [{"concept": "qt_engagement", "source_field": "engagement_score"}],
        "filters": [],
        "required_filters": [],
        "concept_defs": [],
        "extra_datasource_ids": [],
    }
    control = _control(
        dimension="Department",
        dimension_key="qt_gd7mvu210d",
        source_field="_n1453318286_",
    )
    active_clauses = build_active_filter_clauses(
        {"Department": ["Finance and Accounting"]},
        [control],
    )

    body = build_component_request_body(
        report_id="report-1",
        page_id="page-1",
        component=component,
        filter_definitions={},
        active_filter_clauses=active_clauses,
    )
    spec = body["dataRequest"][0]["datasetSpec"]
    assert spec["dsFilterOverrides"] == []
    assert len(spec["filters"]) == 1
    assert spec["filters"][0].get("isCanvasFilter") is True
    assert spec["filters"][0]["filterDefinition"]["filterExpression"][
        "stringValues"
    ] == ["Finance and Accounting"]


def test_empty_active_filters_emit_no_clauses():
    assert build_active_filter_clauses({}, []) == []
    assert build_active_filter_clauses({"Department": []}, []) == []
