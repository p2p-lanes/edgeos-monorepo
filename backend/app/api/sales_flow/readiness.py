"""Whether a sales flow can actually complete a sale.

Design: sdd/sales-flows-rediseno slice 8. The flow list showed
configuration — name, slug, type, visibility. Configuration does not tell
an operator that a flow is broken. A flow with no enabled steps looks
exactly like a working one in that table, and the buyer is the first to
find out: the empty checkout step that started this redesign was a flow in
that state.

This module answers a different question. It reports what each flow is
missing, in the buyer's terms rather than the schema's.

A blocker means the flow cannot complete a sale today. A warning means the
flow works but does something an operator does not usually intend.
"""

import uuid
from typing import Any

from sqlalchemy import and_, or_
from sqlmodel import Session, col, select

from app.api.approval_strategy.models import ApprovalStrategies
from app.api.approval_strategy.schemas import ApprovalStrategyType
from app.api.sales_flow.models import SalesFlows
from app.api.sales_flow.schemas import (
    SalesFlowReadiness,
    SalesFlowType,
    SalesFlowVisibility,
)

# Blocker codes — the flow cannot complete a sale.
NO_STEPS = "no_steps"
SELLS_NOTHING = "sells_nothing"
NO_FORM = "no_form"

# Warning codes — the flow works, but not the way most operators expect.
UNLISTED = "unlisted"
ACCEPTS_EVERYONE = "accepts_everyone"


def flow_readiness(session: Session, flow: SalesFlows) -> SalesFlowReadiness:
    """What `flow` is missing before it can sell."""
    return flows_readiness(session, flow.popup_id, [flow])[0]


def _approval_strategies(
    session: Session, popup_id: uuid.UUID, flow_ids: list[uuid.UUID]
) -> tuple[dict[uuid.UUID, ApprovalStrategies], ApprovalStrategies | None]:
    """Each flow's own override and the gathering default, in one query.

    The same rows ``get_override_by_flow`` and ``get_by_popup`` would read
    one flow at a time.
    """
    rows = session.exec(
        select(ApprovalStrategies).where(
            or_(
                col(ApprovalStrategies.sales_flow_id).in_(flow_ids),
                and_(
                    ApprovalStrategies.popup_id == popup_id,
                    col(ApprovalStrategies.sales_flow_id).is_(None),
                ),
            )
        )
    ).all()
    overrides: dict[uuid.UUID, ApprovalStrategies] = {}
    popup_default: ApprovalStrategies | None = None
    for row in rows:
        if row.sales_flow_id is None:
            popup_default = popup_default or row
        else:
            overrides.setdefault(row.sales_flow_id, row)
    return overrides, popup_default


def flows_readiness(
    session: Session, popup_id: uuid.UUID, flows: list[SalesFlows]
) -> list[SalesFlowReadiness]:
    """What each of a popup's `flows` is missing before it can sell.

    Reads every table once for all flows rather than once per flow: the
    flow list asks for all of them together.
    """
    from app.api.form_field.crud import form_fields_crud
    from app.services.restrictions.offering import (
        enabled_steps_by_flow,
        flows_offered_product_ids,
    )

    if not flows:
        return []
    flow_ids = [flow.id for flow in flows]

    steps_by_flow = enabled_steps_by_flow(session, flow_ids)
    offered_by_flow = flows_offered_product_ids(
        session, popup_id, flow_ids, steps_by_flow=steps_by_flow
    )
    schemas = form_fields_crud.build_schemas_for_flows(session, popup_id, flows)
    has_application = any(flow.type == SalesFlowType.application for flow in flows)
    overrides, popup_default = (
        _approval_strategies(session, popup_id, flow_ids)
        if has_application
        else ({}, None)
    )

    return [
        _readiness(
            flow,
            step_count=len(steps_by_flow[flow.id]),
            offered=offered_by_flow[flow.id],
            schema=schemas[flow.id],
            override=overrides.get(flow.id),
            popup_default=popup_default,
        )
        for flow in flows
    ]


def _readiness(
    flow: SalesFlows,
    *,
    step_count: int,
    offered: set[uuid.UUID],
    schema: dict[str, Any],
    override: ApprovalStrategies | None,
    popup_default: ApprovalStrategies | None,
) -> SalesFlowReadiness:
    field_count = len(schema["base_fields"]) + len(schema["custom_fields"])
    is_application = flow.type == SalesFlowType.application
    # Mirrors ``approval_strategies_crud.get_by_flow``: the flow's override,
    # else the gathering default, else the implicit auto-accept.
    strategy_type: ApprovalStrategyType | None = None
    has_strategy = False
    if is_application:
        explicit = override or popup_default
        has_strategy = explicit is not None
        strategy_type = (
            explicit.strategy_type
            if explicit is not None
            else ApprovalStrategyType.AUTO_ACCEPT
        )

    blockers: list[str] = []
    if step_count == 0:
        # No enabled step means the checkout renders nothing at all. This is
        # the state the redesign opened on.
        blockers.append(NO_STEPS)
    elif not offered:
        # Steps exist but name no active product, so every step is empty.
        blockers.append(SELLS_NOTHING)
    if is_application and field_count == 0:
        blockers.append(NO_FORM)

    warnings: list[str] = []
    if flow.visibility == SalesFlowVisibility.direct_url_only:
        warnings.append(UNLISTED)
    if strategy_type == ApprovalStrategyType.AUTO_ACCEPT:
        warnings.append(ACCEPTS_EVERYONE)

    return SalesFlowReadiness(
        flow_id=flow.id,
        enabled_step_count=step_count,
        offered_product_count=len(offered),
        form_field_count=field_count,
        has_approval_strategy=has_strategy,
        blockers=blockers,
        warnings=warnings,
    )
