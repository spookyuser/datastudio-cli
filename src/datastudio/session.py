from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from .dashboard_indexer import IndexedDashboard


def default_session_path() -> Path:
    return Path(".datastudio") / "session.json"


def save_session(session: IndexedDashboard, path: Path | None = None) -> Path:
    session_path = path or default_session_path()
    session_path.parent.mkdir(parents=True, exist_ok=True)
    session_path.write_text(json.dumps(asdict(session), indent=2), encoding="utf-8")
    return session_path


def load_session(path: Path | None = None) -> IndexedDashboard:
    session_path = path or default_session_path()
    if not session_path.exists():
        raise RuntimeError(
            "No persisted session found. Run 'datastudio connect <dashboard-url>' first."
        )
    payload = json.loads(session_path.read_text(encoding="utf-8"))
    return IndexedDashboard.from_dict(payload)
