from __future__ import annotations

from collections import deque
from typing import Any


def normalize_component_result_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise RuntimeError("Component data response is not a JSON object.")
    _raise_on_error_status(payload)

    container = _resolve_result_container(payload)
    columns = _extract_result_columns(container)
    rows = _extract_result_rows(container)

    if not columns and rows:
        columns = [f"column_{idx}" for idx in range(1, len(rows[0]) + 1)]

    row_count = _extract_row_count(container, rows)
    return {
        "columns": columns,
        "rows": rows,
        "row_count": row_count,
    }


def _raise_on_error_status(payload: dict[str, Any]) -> None:
    status = payload.get("errorStatus")
    if not isinstance(status, dict):
        data_response = payload.get("dataResponse")
        if isinstance(data_response, list) and data_response:
            first = data_response[0]
            if isinstance(first, dict):
                nested = first.get("errorStatus")
                if isinstance(nested, dict):
                    status = nested
    if isinstance(status, dict):
        reason = status.get("reasonStr")
        code = status.get("code")
        if isinstance(reason, str) and reason.strip():
            raise RuntimeError(reason.strip())
        if code is not None:
            raise RuntimeError(f"error code {code}")


def _resolve_result_container(payload: dict[str, Any]) -> dict[str, Any]:
    queue: deque[Any] = deque([payload])
    while queue:
        current = queue.popleft()
        if isinstance(current, dict):
            if _looks_like_result_container(current):
                return current
            for key in (
                "dataResponse",
                "dataSubset",
                "response",
                "responses",
                "result",
                "results",
                "payload",
                "data",
            ):
                child = current.get(key)
                if child is not None:
                    queue.append(child)
            continue
        if isinstance(current, list):
            queue.extend(current)
    raise RuntimeError(
        "Component data response did not include tabular result content."
    )


def _looks_like_result_container(candidate: dict[str, Any]) -> bool:
    if not isinstance(candidate, dict):
        return False
    if "columns" in candidate and "rows" in candidate:
        return True
    table_dataset = _extract_table_dataset(candidate)
    if table_dataset is None:
        return False
    return any(
        key in table_dataset for key in ("columnInfo", "rows", "row", "rowCount")
    )


def _extract_table_dataset(container: dict[str, Any]) -> dict[str, Any] | None:
    direct = container.get("tableDataset")
    if isinstance(direct, dict):
        return direct
    dataset = container.get("dataset")
    if isinstance(dataset, dict):
        nested = dataset.get("tableDataset")
        if isinstance(nested, dict):
            return nested
    return None


def _extract_result_columns(container: dict[str, Any]) -> list[str]:
    raw_columns = container.get("columns")
    if isinstance(raw_columns, list):
        parsed = [_normalize_column_name(item) for item in raw_columns]
        return [item for item in parsed if item]

    table_dataset = _extract_table_dataset(container)
    if not table_dataset:
        return []
    column_info = table_dataset.get("columnInfo")
    if not isinstance(column_info, list):
        return []

    output: list[str] = []
    for item in column_info:
        name = _normalize_column_name(item)
        if name:
            output.append(name)
    return output


def _normalize_column_name(raw: Any) -> str:
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict):
        for key in ("displayName", "name", "id"):
            value = raw.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        # Handle nested conceptInfo structure from Looker Studio API
        concept_info = raw.get("conceptInfo")
        if isinstance(concept_info, dict):
            dn = concept_info.get("displayName")
            if isinstance(dn, str) and dn.strip():
                return dn.strip()
            cid = concept_info.get("id")
            if isinstance(cid, dict):
                for key in ("displayName", "name"):
                    value = cid.get(key)
                    if isinstance(value, str) and value.strip():
                        return value.strip()
            for key in ("name", "id"):
                value = concept_info.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
    return ""


def _extract_result_rows(container: dict[str, Any]) -> list[list[Any]]:
    if isinstance(container.get("rows"), list):
        return _coerce_rows(container["rows"])

    table_dataset = _extract_table_dataset(container)
    if table_dataset is None:
        return []
    columnar_rows = _coerce_columnar_rows(table_dataset)
    if columnar_rows:
        return columnar_rows
    for key in ("rows", "row"):
        raw_rows = table_dataset.get(key)
        if isinstance(raw_rows, list):
            return _coerce_rows(raw_rows)
    return []


def _coerce_columnar_rows(table_dataset: dict[str, Any]) -> list[list[Any]]:
    raw_columns = table_dataset.get("column")
    if not isinstance(raw_columns, list):
        return []

    row_count = 0
    for key in ("size", "rowCount", "totalCount"):
        value = table_dataset.get(key)
        if isinstance(value, int):
            row_count = max(row_count, value)
        elif isinstance(value, str) and value.isdigit():
            row_count = max(row_count, int(value))

    parsed_columns: list[list[Any]] = []
    for column in raw_columns:
        parsed = _coerce_column_values(column)
        parsed_columns.append(parsed)
        row_count = max(row_count, len(parsed))

    if row_count <= 0:
        return []

    normalized_columns: list[list[Any]] = []
    for column in parsed_columns:
        if len(column) < row_count:
            normalized_columns.append(column + [None] * (row_count - len(column)))
        else:
            normalized_columns.append(column[:row_count])

    rows: list[list[Any]] = []
    for row_index in range(row_count):
        rows.append([column[row_index] for column in normalized_columns])
    return rows


def _coerce_column_values(column: Any) -> list[Any]:
    if not isinstance(column, dict):
        return []

    null_indexes = {
        int(value)
        for value in column.get("nullIndex", [])
        if isinstance(value, int) or (isinstance(value, str) and value.isdigit())
    }
    values: list[Any] = []
    value_type: str | None = None
    for key in (
        "stringColumn",
        "longColumn",
        "doubleColumn",
        "floatColumn",
        "boolColumn",
    ):
        raw_group = column.get(key)
        if not isinstance(raw_group, dict):
            continue
        raw_values = raw_group.get("values")
        if isinstance(raw_values, list):
            values = raw_values
            value_type = key
            break

    if not values and not null_indexes:
        return []

    size = len(values) + len(null_indexes)
    parsed: list[Any] = []
    value_cursor = 0
    for idx in range(size):
        if idx in null_indexes:
            parsed.append(None)
            continue
        if value_cursor >= len(values):
            parsed.append(None)
            continue
        parsed.append(_coerce_typed_value(values[value_cursor], value_type))
        value_cursor += 1
    return parsed


def _coerce_typed_value(value: Any, value_type: str | None) -> Any:
    if value_type in ("longColumn",) and isinstance(value, str):
        if value.isdigit() or (value.startswith("-") and value[1:].isdigit()):
            return int(value)
    if value_type in ("doubleColumn", "floatColumn") and isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return value
    return value


def _coerce_rows(raw_rows: list[Any]) -> list[list[Any]]:
    parsed: list[list[Any]] = []
    for row in raw_rows:
        if isinstance(row, list):
            parsed.append([_extract_cell_value(cell) for cell in row])
            continue
        if isinstance(row, dict):
            for key in ("cells", "values", "value"):
                cell_values = row.get(key)
                if isinstance(cell_values, list):
                    parsed.append([_extract_cell_value(cell) for cell in cell_values])
                    break
            else:
                parsed.append([_extract_cell_value(value) for value in row.values()])
            continue
        parsed.append([_extract_cell_value(row)])
    return parsed


def _extract_cell_value(cell: Any) -> Any:
    if isinstance(cell, dict):
        for key in (
            "formattedValue",
            "displayValue",
            "stringValue",
            "value",
            "doubleValue",
            "floatValue",
            "numberValue",
            "int64Value",
            "boolValue",
        ):
            value = cell.get(key)
            if value is not None:
                return value
        if len(cell) == 1:
            only_value = next(iter(cell.values()))
            return _extract_cell_value(only_value)
    return cell


def _extract_row_count(container: dict[str, Any], rows: list[list[Any]]) -> int:
    for key in ("row_count", "rowCount", "numRows", "totalRows"):
        value = container.get(key)
        if isinstance(value, int):
            return value
        if isinstance(value, str) and value.isdigit():
            return int(value)

    table_dataset = _extract_table_dataset(container)
    if isinstance(table_dataset, dict):
        for key in ("rowCount", "size", "totalCount"):
            value = table_dataset.get(key)
            if isinstance(value, int):
                return value
            if isinstance(value, str) and value.isdigit():
                return int(value)

    return len(rows)
