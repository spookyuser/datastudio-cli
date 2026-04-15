from __future__ import annotations

import difflib
from typing import Callable, Sequence, TypeVar

T = TypeVar("T")


def resolve_by_name(
    items: Sequence[T],
    target: str,
    *,
    name_fn: Callable[[T], str],
    alt_names_fn: Callable[[T], list[str]] | None = None,
    entity: str = "item",
    hint: str = "",
    cutoff: float = 0.45,
) -> tuple[T, int, str]:
    if not items:
        raise RuntimeError(f"No {entity}s found.")

    if target.isdigit():
        idx = int(target)
        if idx < 1 or idx > len(items):
            zero_hint = (
                " (indexing is 1-based — try 1 for the first item)" if idx == 0 else ""
            )
            raise RuntimeError(
                f"{entity.capitalize()} index {idx} is out of range. "
                f"Expected 1-{len(items)}{zero_hint}."
            )
        return items[idx - 1], idx, "index"

    normalized = " ".join(target.split()).casefold()

    for idx, item in enumerate(items, start=1):
        if name_fn(item).casefold() == normalized:
            return item, idx, "name"
        if alt_names_fn:
            for alt in alt_names_fn(item):
                if alt.casefold() == normalized:
                    return item, idx, "name"

    # Substring match: prefer items where the target is a substring of the name
    substring_matches: list[tuple[T, int]] = []
    for idx, item in enumerate(items, start=1):
        name = name_fn(item).casefold()
        if normalized in name or name in normalized:
            substring_matches.append((item, idx))
    if len(substring_matches) == 1:
        item, idx = substring_matches[0]
        return item, idx, "substring"

    candidates = [name_fn(item) for item in items]
    if alt_names_fn:
        candidates += [alt for item in items for alt in alt_names_fn(item)]
    fuzzy = difflib.get_close_matches(target, candidates, n=1, cutoff=cutoff)
    if not fuzzy:
        msg = f"No {entity} matched '{target}'."
        if hint:
            msg += f" {hint}"
        raise RuntimeError(msg)

    match = fuzzy[0]
    for idx, item in enumerate(items, start=1):
        if name_fn(item) == match:
            return item, idx, "fuzzy"
        if alt_names_fn:
            if match in alt_names_fn(item):
                return item, idx, "fuzzy"
    raise RuntimeError(f"No {entity} matched '{target}'.")
