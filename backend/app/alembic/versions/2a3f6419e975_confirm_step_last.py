"""Make Review & Confirm the last step of every sales flow.

From now on, in a flow that has a `confirm` step, every other step (any
template, enabled or not) must sort before the first confirm step; the API
rejects reorders that break this. This brings existing flows in line: in
each flow that breaks the rule, the non-confirm steps after the first confirm
move to just before it, keeping their relative order, and the flow's orders
are renumbered 0..n-1. Extra confirm steps stay after the first one. Flows
without a confirm step are not touched.

Ordering matches app/api/ticketing_step/ordering.py: by `order`, a confirm
step after other steps of equal order, then by id. Self-contained on
purpose: later changes to the app must not alter what this migration did.

Runs as the migration user, which bypasses RLS, so every tenant's flows are
covered in one pass.

Revision ID: 2a3f6419e975
Revises: f3a8c2d6e9b1
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision: str = "2a3f6419e975"
down_revision: str | Sequence[str] | None = "f3a8c2d6e9b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

CONFIRM_STEP_TYPE = "confirm"


def _is_confirm(step: dict[str, Any]) -> bool:
    return step["step_type"] == CONFIRM_STEP_TYPE


def _sort_key(step: dict[str, Any]) -> tuple[int, bool, str]:
    return (step["order"] or 0, _is_confirm(step), str(step["id"]))


def reorder_flow_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """The flow's steps in their fixed order, or None if already valid.

    Each step is a mapping with ``id``, ``step_type`` and ``order``. The
    anchor is the first confirm step; other confirm steps stay after it.
    """
    ordered = sorted(steps, key=_sort_key)
    confirm_index = next(
        (i for i, s in enumerate(ordered) if _is_confirm(s)),
        None,
    )
    if confirm_index is None:
        return None
    after = ordered[confirm_index + 1 :]
    moved = [s for s in after if not _is_confirm(s)]
    if not moved:
        return None
    return [
        *ordered[:confirm_index],
        *moved,
        ordered[confirm_index],
        *(s for s in after if _is_confirm(s)),
    ]


def fix_flows(connection: sa.Connection, flow_ids: list[Any] | None = None) -> int:
    """Apply `reorder_flow_steps` to every flow (or only `flow_ids`) that has
    a confirm step. Returns how many flows were changed."""
    query = (
        'SELECT id, sales_flow_id, step_type, "order" '
        "FROM ticketingsteps "
        "WHERE sales_flow_id IN ("
        "  SELECT sales_flow_id FROM ticketingsteps WHERE step_type = :confirm"
        ")"
    )
    params: dict[str, Any] = {"confirm": CONFIRM_STEP_TYPE}
    if flow_ids is not None:
        query += " AND sales_flow_id = ANY(:flow_ids)"
        params["flow_ids"] = list(flow_ids)
    rows = connection.execute(sa.text(query), params).mappings()

    by_flow: dict[Any, list[dict[str, Any]]] = {}
    for row in rows:
        by_flow.setdefault(row["sales_flow_id"], []).append(dict(row))

    changed = 0
    for steps in by_flow.values():
        fixed = reorder_flow_steps(steps)
        if fixed is None:
            continue
        changed += 1
        for index, step in enumerate(fixed):
            if step["order"] != index:
                connection.execute(
                    sa.text('UPDATE ticketingsteps SET "order" = :o WHERE id = :id'),
                    {"o": index, "id": step["id"]},
                )
    return changed


def upgrade() -> None:
    fix_flows(op.get_bind())


def downgrade() -> None:
    # No-op: the previous positions put steps where the buyer could not reach
    # them before paying. Nothing depends on restoring them.
    pass
