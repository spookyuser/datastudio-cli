from __future__ import annotations

import json
import re
from typing import Any

import httpx


_REPORT_ID_RE = re.compile(r"/reporting/([0-9a-fA-F-]{36})")
_REPORT_ENDPOINT = "https://datastudio.google.com/getReport"
_COMPONENT_DATA_ENDPOINT = "https://datastudio.google.com/batchedDataV2"


def extract_report_id(dashboard_url: str) -> str:
    match = _REPORT_ID_RE.search(dashboard_url)
    if not match:
        raise ValueError(
            "Could not parse report ID from dashboard URL. "
            "Expected a URL containing '/reporting/<report-id>'."
        )
    return match.group(1)


def strip_xssi_prefix(text: str) -> str:
    if text.startswith(")]}'"):
        lines = text.splitlines()
        return "\n".join(lines[2:])
    return text


_ERROR_CODE_HINTS = {
    3: "invalid argument (often: report not publicly shared, wrong API host, or unparseable request)",
    5: "not found (report id may be wrong)",
    7: "permission denied (report is not publicly shared with anonymous viewers)",
    16: "unauthenticated (sign-in required for this report)",
}


def _extract_error_detail(raw_response: str) -> str:
    cleaned = strip_xssi_prefix(raw_response)
    try:
        payload = json.loads(cleaned)
    except json.JSONDecodeError:
        compact = " ".join(cleaned.split())
        return compact[:160] if compact else "unknown error"

    if isinstance(payload, dict):
        status = payload.get("errorStatus")
        if isinstance(status, dict):
            reason = status.get("reasonStr")
            code = status.get("code")
            details = status.get("details")
            if isinstance(reason, str) and reason.strip():
                return reason.strip()
            if code is not None:
                detail_text = ""
                if isinstance(details, list) and details:
                    first = details[0]
                    if isinstance(first, dict):
                        msg = first.get("detail") or first.get("message")
                        if isinstance(msg, str) and msg.strip():
                            detail_text = f" \u2014 {msg.strip()}"
                hint = _ERROR_CODE_HINTS.get(code) if isinstance(code, int) else None
                if hint:
                    return f"errorStatus code {code} ({hint}){detail_text}"
                return f"errorStatus code {code}{detail_text}"
        reason = payload.get("reason")
        if isinstance(reason, str) and reason.strip():
            return reason.strip()
    return "unknown error"


def post_json(url: str, body: dict[str, Any], *, context: str) -> dict[str, Any]:
    try:
        response = httpx.post(
            url, json=body, headers={"content-type": "application/json"}, timeout=60
        )
        response.raise_for_status()
        response_text = response.text
    except httpx.HTTPStatusError as exc:
        detail = _extract_error_detail(exc.response.text)
        raise RuntimeError(
            f"Failed to {context} (HTTP {exc.response.status_code}): {detail}"
        ) from exc
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Failed to {context}: {exc}") from exc

    cleaned = strip_xssi_prefix(response_text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Failed to parse {context} response as JSON.") from exc


def fetch_report_payload(report_id: str) -> dict[str, Any]:
    request_body = {
        "reportId": report_id,
        "includePages": True,
        "updateViewedDate": True,
        "updateFirestore": True,
        "draftRequestMode": 0,
        "mobileFriendlyView": False,
    }
    parsed = post_json(
        _REPORT_ENDPOINT,
        request_body,
        context="fetch report metadata",
    )
    if "reportConfig" not in parsed:
        raise RuntimeError("Report metadata response did not include 'reportConfig'.")
    return parsed


def fetch_component_payload(
    *,
    component_id: str,
    request_body: dict[str, Any],
) -> dict[str, Any]:
    return post_json(
        _COMPONENT_DATA_ENDPOINT,
        request_body,
        context=f"fetch component data for '{component_id}'",
    )
