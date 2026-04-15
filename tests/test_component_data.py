from __future__ import annotations

from typing import Any

from datastudio.component_data import fetch_component_result_data


def _component(component_id: str) -> dict[str, Any]:
    return {
        "component_id": component_id,
        "datasource_id": "ds-staff",
        "dimensions": [{"concept": "qt_answer"}],
        "metrics": [{"concept": "qt_percent"}],
    }


def test_fetch_component_result_data_normalizes_table_dataset_shape() -> None:
    def fetch_payload(
        report_id: str,
        page_id: str,
        component: dict[str, Any],
    ) -> dict[str, Any]:
        assert report_id == "r-1"
        assert page_id == "p-1"
        assert component["component_id"] == "cmp-1"
        return {
            "dataResponse": [
                {
                    "dataSubset": [
                        {
                            "dataset": {
                                "tableDataset": {
                                    "columnInfo": [
                                        {"name": "Response"},
                                        {"displayName": "Share"},
                                    ],
                                    "rows": [
                                        {
                                            "cells": [
                                                {"stringValue": "Yes"},
                                                {"doubleValue": 34.6},
                                            ]
                                        },
                                        {
                                            "cells": [
                                                {"stringValue": "No"},
                                                {"doubleValue": 65.4},
                                            ]
                                        },
                                    ],
                                    "rowCount": 2,
                                }
                            }
                        }
                    ]
                }
            ]
        }

    results = fetch_component_result_data(
        "r-1",
        "p-1",
        [_component("cmp-1")],
        fetch_payload=fetch_payload,
    )

    assert results == [
        {
            "component_id": "cmp-1",
            "columns": ["Response", "Share"],
            "rows": [["Yes", 34.6], ["No", 65.4]],
            "row_count": 2,
        }
    ]


def test_fetch_component_result_data_normalizes_columns_rows_shape() -> None:
    def fetch_payload(
        report_id: str,
        page_id: str,
        component: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "result": {
                "columns": ["Category", "Value"],
                "rows": [["A", 10], ["B", 20]],
            }
        }

    results = fetch_component_result_data(
        "r-1",
        "p-1",
        [_component("cmp-1")],
        fetch_payload=fetch_payload,
    )

    assert results[0]["columns"] == ["Category", "Value"]
    assert results[0]["rows"] == [["A", 10], ["B", 20]]
    assert results[0]["row_count"] == 2
    assert "error" not in results[0]


def test_fetch_component_result_data_captures_payload_error_status() -> None:
    def fetch_payload(
        report_id: str,
        page_id: str,
        component: dict[str, Any],
    ) -> dict[str, Any]:
        return {"errorStatus": {"code": 13, "reasonStr": "INTERNAL"}}

    results = fetch_component_result_data(
        "r-1",
        "p-1",
        [_component("cmp-1")],
        fetch_payload=fetch_payload,
    )

    assert results[0]["component_id"] == "cmp-1"
    assert results[0]["columns"] == []
    assert results[0]["rows"] == []
    assert results[0]["row_count"] == 0
    assert results[0]["error"] == "INTERNAL"


def test_fetch_component_result_data_isolates_component_failures() -> None:
    def fetch_payload(
        report_id: str,
        page_id: str,
        component: dict[str, Any],
    ) -> dict[str, Any]:
        if component["component_id"] == "cmp-2":
            raise RuntimeError("request failed")
        return {
            "result": {
                "columns": ["Category", "Value"],
                "rows": [["A", 10]],
                "rowCount": 1,
            }
        }

    results = fetch_component_result_data(
        "r-1",
        "p-1",
        [_component("cmp-1"), _component("cmp-2")],
        fetch_payload=fetch_payload,
    )

    assert results[0]["component_id"] == "cmp-1"
    assert results[0]["row_count"] == 1
    assert "error" not in results[0]

    assert results[1]["component_id"] == "cmp-2"
    assert results[1]["columns"] == []
    assert results[1]["rows"] == []
    assert results[1]["row_count"] == 0
    assert results[1]["error"] == "request failed"
