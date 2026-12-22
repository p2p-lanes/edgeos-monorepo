"""Review & Confirm is always the last step of its sales flow.

The `confirm` step is where the buyer pays. Anything after it is never
reached before payment, so in a flow that has a confirm step, every other
step (any template, enabled or disabled) must sort before the first confirm
step. Checking only enabled steps would let a disabled step be parked after
confirm and switched on later. Extra confirm steps (which should not exist)
may follow the first one and are not reported: confirm steps are protected,
so reporting them would leave an organiser with an error they cannot fix.

How each write applies the rule:

- create: a step that would land after confirm is placed right before it
  instead (`place_new_step`), so callers that append with ``max(order) + 1``
  keep working;
- PATCH of ``order`` and the reorder endpoint: rejected with 422;
- copy-to-flow: the source is validated, since orders are copied verbatim.

Ordering: steps are sorted by ``order``; a confirm step sorts after any other
step with the same ``order``; remaining ties fall back to ``id``. Every read
of a flow's step list uses this same ordering (`STEP_ORDER_BY`), so what is
validated here is what the portal and the backoffice show.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException, status
from sqlalchemy import text
from sqlmodel import Session, col, select

from app.api.ticketing_step.models import TicketingSteps

CONFIRM_STEP_TYPE = "confirm"

# Most steps a sales flow may have. Real flows have a handful; the cap keeps
# every read of a flow's steps (the builder, checkout, copy-to-flow) well
# inside the API's page limit, so none of them can be silently truncated.
MAX_STEPS_PER_FLOW = 100

# SQL counterpart of `step_sort_key`; `false` sorts before `true` in Postgres.
STEP_ORDER_BY = (
    col(TicketingSteps.order),
    col(TicketingSteps.step_type) == CONFIRM_STEP_TYPE,
    col(TicketingSteps.id),
)


class StepLike(Protocol):
    id: uuid.UUID
    title: str
    step_type: str
    order: int


@dataclass(frozen=True)
class StepView:
    """The fields the rule reads, for a step state that is not persisted yet."""

    id: uuid.UUID
    title: str
    step_type: str
    order: int

    @classmethod
    def of(cls, step: StepLike, **changes: object) -> "StepView":
        values = {
            "id": step.id,
            "title": step.title,
            "step_type": step.step_type,
            "order": step.order,
        }
        values.update(changes)
        return cls(**values)  # type: ignore[arg-type]


def step_sort_key(step: StepLike) -> tuple[int, bool, str]:
    return (step.order or 0, step.step_type == CONFIRM_STEP_TYPE, str(step.id))


def is_confirm(step: StepLike) -> bool:
    return step.step_type == CONFIRM_STEP_TYPE


def find_step_after_confirm(steps: Iterable[StepLike]) -> StepLike | None:
    """The first non-confirm step positioned after the flow's first confirm
    step, or None when the order is valid (or the flow has no confirm)."""
    seen_confirm = False
    for step in sorted(steps, key=step_sort_key):
        if is_confirm(step):
            seen_confirm = True
        elif seen_confirm:
            return step
    return None


def validate_confirm_step_last(steps: Iterable[StepLike]) -> None:
    """Raise 422 if any non-confirm step sits after Review & Confirm."""
    step = find_step_after_confirm(steps)
    if step is None:
        return
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        detail=(
            "Review & Confirm must be the last step. "
            f"Move '{step.title}' before Review & Confirm."
        ),
    )


def confirm_last_order[S: StepLike](steps: Iterable[S]) -> list[S] | None:
    """The steps in an order that satisfies the rule, or None if the current
    order already does.

    Non-confirm steps found after the first confirm move to just before it,
    keeping their relative order. Extra confirm steps stay after it.
    """
    ordered = sorted(steps, key=step_sort_key)
    confirm_index = next((i for i, s in enumerate(ordered) if is_confirm(s)), None)
    if confirm_index is None:
        return None
    after = ordered[confirm_index + 1 :]
    moved = [s for s in after if not is_confirm(s)]
    if not moved:
        return None
    return [
        *ordered[:confirm_index],
        *moved,
        ordered[confirm_index],
        *(s for s in after if is_confirm(s)),
    ]


def lock_flow_steps(session: Session, flow_id: uuid.UUID) -> list[TicketingSteps]:
    """A flow's steps in display order, read fresh under the flow's mutex.

    The mutex is a row lock on the parent ``sales_flows`` row, held until the
    transaction ends. Every write that checks or fixes the order takes it
    first, so two edits to the same flow are serialized even when one of them
    inserts a step (row locks on the existing steps would not see that
    phantom) or the flow has no steps yet. ``FOR NO KEY UPDATE`` conflicts
    with itself but not with the key-share locks that inserts referencing the
    flow take, so unrelated writes (applications, payments) are not blocked.

    The steps are then read with ``populate_existing``: objects the session
    already holds (such as the step a PATCH loaded before waiting for the
    lock) are refreshed from the database, so validation never runs on a
    stale order.
    """
    # Plain SQL: importing the sales_flow package here would be an import cycle.
    session.execute(
        text("SELECT id FROM sales_flows WHERE id = :id FOR NO KEY UPDATE"),
        {"id": flow_id},
    )
    return list(
        session.exec(
            select(TicketingSteps)
            .where(TicketingSteps.sales_flow_id == flow_id)
            .order_by(*STEP_ORDER_BY)
            .execution_options(populate_existing=True)
        ).all()
    )


def validate_flow_with_changes(
    session: Session,
    flow_id: uuid.UUID,
    *,
    changes: dict[uuid.UUID, dict[str, object]] | None = None,
    add: Sequence[StepView] = (),
) -> None:
    """Validate the flow as it would be after applying field `changes` to
    existing steps (by id) and adding `add`.

    Changes are applied to the steps as read under the flow's mutex, not to
    whatever copy the caller loaded earlier.
    """
    changes = changes or {}
    resulting: list[StepLike] = [
        StepView.of(step, **changes[step.id]) if step.id in changes else step
        for step in lock_flow_steps(session, flow_id)
    ]
    resulting.extend(add)
    validate_confirm_step_last(resulting)


def validate_step_count(count: int) -> None:
    """Raise 422 if a flow would end up with more than MAX_STEPS_PER_FLOW."""
    if count > MAX_STEPS_PER_FLOW:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"A sales flow can have at most {MAX_STEPS_PER_FLOW} steps.",
        )


def place_new_step(session: Session, step: TicketingSteps) -> None:
    """Fit a step that is about to be inserted into its flow's order.

    Under the flow's mutex: if the new step would sort after Review & Confirm
    (typically an append with ``max(order) + 1``), it is placed right before
    it instead, and the flow's steps are renumbered 0..n-1. A new confirm
    step that would sort before existing steps ends up last the same way.
    When the order is already valid nothing is touched. A flow that already
    has MAX_STEPS_PER_FLOW steps gets a 422 (checked under the same mutex, so
    concurrent creates can't overshoot it).

    The caller adds `step` and commits; renumbered existing steps are part of
    the same transaction (only rows whose order changed are written).
    """
    existing = lock_flow_steps(session, step.sales_flow_id)
    validate_step_count(len(existing) + 1)
    fixed = confirm_last_order([*existing, step])
    if fixed is None:
        return
    for index, s in enumerate(fixed):
        if s.order != index:
            s.order = index
