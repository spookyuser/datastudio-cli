from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_RUNTIME_STATE_PATH = Path(".datastudio") / "state.json"


def read_runtime_state() -> dict[str, Any]:
    if not _RUNTIME_STATE_PATH.exists():
        return {}
    try:
        return json.loads(_RUNTIME_STATE_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def write_runtime_state(update: dict[str, Any]) -> None:
    state = read_runtime_state()
    state.update(update)
    _RUNTIME_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _RUNTIME_STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def write_runtime_state_fresh(state: dict[str, Any]) -> None:
    _RUNTIME_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _RUNTIME_STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")
