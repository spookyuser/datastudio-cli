# datastudio-cli

A CLI for querying Looker / Data Studio dashboards via the public `batchedDataV2` endpoint. Ships with an optional Claude Code plugin (`plugin/`) whose `datastudio-qa` skill teaches Claude to verify dashboard numbers against a source Excel file.

## What you need

1. **Python 3.11+** and [`uv`](https://docs.astral.sh/uv/).
2. **Dashboard URL** — a Looker Studio reporting URL shared with anonymous viewers.
3. *(Optional, for QA)* A source `.xlsx` that the dashboard was built from.

No API keys, no auth. The CLI reads Looker Studio's public `batchedDataV2` endpoint.

## Claude Code plugin

The QA workflow is packaged separately in `plugin/`. Install it so Claude can drive the CLI for you:

- **Local dev**: launch Claude Code with `claude --plugin-dir ./plugin` from the repo root.
- **As a plugin**: `/plugin install` pointing at `plugin/` (or a published copy of it).

Once loaded, prompts like these auto-trigger the `datastudio-qa` skill:

- "QA the dashboard against the Excel"
- "Verify the Overall Engagement page"
- "Check what happens when I filter Contract Hire to Local"
- "Audit the dashboard against the source Excel"

Claude will run the CLI — connect, navigate pages, extract component data, apply filters, compare to Excel, and report discrepancies. See `plugin/skills/datastudio-qa/SKILL.md` for the workflow.

## Running the CLI yourself

```bash
uv run datastudio connect "https://lookerstudio.google.com/u/0/reporting/<id>/page/<page-id>"
uv run datastudio pages
uv run datastudio go "<page name>"
uv run datastudio data --format json
uv run datastudio filter <Dimension> <Value>
uv run datastudio filter reset
```

Session state persists in `.datastudio/` so each command doesn't re-auth.

## Command reference

All commands exit `0` on success and emit JSON (except `data --format table|csv`).

| Command | Returns |
|---------|---------|
| `connect <url>` | `dashboard_title`, `session_id`, `data_page_count`, `global_filter_count` |
| `pages [--all]` | `page_count`, `pages[{index, page_id, name, is_divider}]`. `--all` includes dividers. |
| `go <name\|index>` | `page`, `matched_by` (`index`/`name`/`fuzzy`), `render_wait` |
| `data [--format table\|json\|csv] [--component <token>]` | `components[].value_data{columns, rows, row_count, error?}`, `active_filters` |
| `filters [--page <name\|index>]` | `filters[{dimension, dimension_key, scope, page_ids, multi_select, active_values, options}]` |
| `filter <dim> <value>…` | `action=apply`, `dimension`, `values`, `active_filters`, `staff_count_delta` |
| `filter reset [<dim>]` | `action=reset`, `reset_scope` (`all`/`dimension`), `active_filters`, `staff_count_delta` |

`data --format csv` emits one block per non-filter component (filter components are skipped), separated by a blank row:

```
# <component name> (<type>)
<column 1>,<column 2>,...
<row 1 values>
<row 2 values>
...
```

Because each component has its own columns, this isn't a single flat table — it's a concatenation. For a single-table dump, pick one component with `--component <token>`. For a spreadsheet that mixes heterogeneous components, use `--format json` and flatten to your preferred shape.

## Tests

```bash
uv run pytest
```
