from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable
import uuid

from ..dashboard_indexer import IndexedDashboard


@dataclass(frozen=True)
class ConnectResult:
    session: IndexedDashboard
    data_page_count: int
    global_filter_count: int


def generate_session_id() -> str:
    return f"ls_{uuid.uuid4().hex[:12]}"


def connect_dashboard(
    dashboard_url: str,
    *,
    build_dashboard_index: Callable[..., IndexedDashboard],
    save_session: Callable[[IndexedDashboard], Any],
    write_runtime_state_fresh: Callable[[dict[str, Any]], Any],
    session_id_factory: Callable[[], str] = generate_session_id,
) -> ConnectResult:
    session_id = session_id_factory()
    indexed = build_dashboard_index(dashboard_url, session_id=session_id)
    save_session(indexed)
    write_runtime_state_fresh({})

    data_page_count = sum(1 for page in indexed.pages if not page.is_divider)
    global_filter_count = sum(1 for item in indexed.filters if item.scope == "global")
    return ConnectResult(
        session=indexed,
        data_page_count=data_page_count,
        global_filter_count=global_filter_count,
    )
