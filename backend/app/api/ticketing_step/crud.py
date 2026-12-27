import uuid
from copy import deepcopy

from fastapi import HTTPException, status
from sqlmodel import Session, func, select

from app.api.attendee_category.crud import attendee_categories_crud
from app.api.shared.crud import BaseCRUD
from app.api.ticketing_step.models import TicketingSteps
from app.api.ticketing_step.ordering import (
    STEP_ORDER_BY,
    lock_flow_steps,
    validate_confirm_step_last,
    validate_step_count,
)
from app.api.ticketing_step.schemas import (
    TicketingStepCreate,
    TicketingStepPublic,
    TicketingStepUpdate,
)


class TicketingStepsCRUD(
    BaseCRUD[TicketingSteps, TicketingStepCreate, TicketingStepUpdate]
):
    def __init__(self) -> None:
        super().__init__(TicketingSteps)

    def _assert_no_active_patron_preset(
        self,
        session: Session,
        flow_id: uuid.UUID,
        exclude_id: uuid.UUID | None = None,
    ) -> None:
        """Raise 422 if `flow_id` already has an enabled patron-preset step
        (sdd/sales-flows-rediseno slice 2) — mirrors the DB-level
        `uq_ticketing_step_patron_flow` partial unique index."""
        stmt = select(TicketingSteps).where(
            TicketingSteps.sales_flow_id == flow_id,
            TicketingSteps.template == "patron-preset",
            TicketingSteps.is_enabled == True,  # noqa: E712
        )
        if exclude_id is not None:
            stmt = stmt.where(TicketingSteps.id != exclude_id)
        existing = session.exec(stmt).first()
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "This sales flow already has a Patron step. "
                    "Only one Patron step is allowed per sales flow."
                ),
            )

    def find_by_popup(
        self,
        session: Session,
        popup_id: uuid.UUID,
        skip: int = 0,
        limit: int = 100,
    ) -> tuple[list[TicketingSteps], int]:
        """Every step of a popup, across all of its flows — the admin
        cross-flow surface. Use `find_by_flow` to read one flow's list."""
        statement = (
            select(TicketingSteps)
            .where(TicketingSteps.popup_id == popup_id)
            .order_by(*STEP_ORDER_BY)
        )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        statement = statement.offset(skip).limit(limit)
        results = list(session.exec(statement).all())

        return results, total

    def find_by_flow(
        self,
        session: Session,
        flow_id: uuid.UUID,
        skip: int = 0,
        limit: int = 100,
    ) -> tuple[list[TicketingSteps], int]:
        """The step list of `flow_id` — the only way to read steps for a
        flow (sdd/sales-flows-rediseno slice 2). An empty result means the
        flow has no steps, never that it should borrow someone else's."""
        statement = (
            select(TicketingSteps)
            .where(TicketingSteps.sales_flow_id == flow_id)
            .order_by(*STEP_ORDER_BY)
        )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        statement = statement.offset(skip).limit(limit)
        results = list(session.exec(statement).all())

        return results, total

    def find_portal_by_flow(
        self,
        session: Session,
        flow_id: uuid.UUID,
    ) -> list[TicketingSteps]:
        """Enabled steps of `flow_id`, ordered. The portal read path — no
        auth required, and no fallback: what this flow owns is what the
        buyer sees."""
        statement = (
            select(TicketingSteps)
            .where(
                TicketingSteps.sales_flow_id == flow_id,
                TicketingSteps.is_enabled == True,  # noqa: E712
            )
            .order_by(*STEP_ORDER_BY)
        )
        return list(session.exec(statement).all())

    def copy_steps_to_flow(
        self,
        session: Session,
        *,
        tenant_id: uuid.UUID,
        popup_id: uuid.UUID,
        target_flow_id: uuid.UUID,
        source_flow_id: uuid.UUID,
    ) -> int:
        """Copy `source_flow_id`'s steps into `target_flow_id` as new rows.

        This is how a flow gets steps without inheriting any
        (sdd/sales-flows-rediseno R3): copying is a one-time event, after
        which the two flows are independent and editing either never
        reaches the other. Copying a flow with no steps yields none, which
        is the honest answer.

        The target's existing steps are deleted first, so this genuinely
        REPLACES rather than appends — matching what the create screen
        promises when it offers to start from another flow.
        """
        source, total = self.find_by_flow(session, source_flow_id, limit=1000)
        # The copy keeps each step's order, so it is valid exactly when the
        # source is. Checked before the target's steps are touched.
        validate_step_count(total)
        validate_confirm_step_last(source)

        # Held until the commit, so a step created on the target meanwhile
        # can't survive next to the copied ones and end up after Review &
        # Confirm.
        existing = lock_flow_steps(session, target_flow_id)
        for step in existing:
            session.delete(step)
        session.flush()

        target_categories = {
            category.key: str(category.id)
            for category in attendee_categories_crud.list_by_flow(
                session, target_flow_id
            )
        }
        category_id_map = {
            str(category.id): target_categories[category.key]
            for category in attendee_categories_crud.list_by_flow(
                session, source_flow_id
            )
            if category.key in target_categories
        }
        for step in source:
            template_config = deepcopy(step.template_config)
            if step.template == "ticket-select" and template_config:
                for section in template_config.get("sections") or []:
                    if not isinstance(section, dict):
                        continue
                    category_ids = section.get("attendee_categories")
                    if isinstance(category_ids, list):
                        # Keys survive cloning; UUIDs belong to a single flow.
                        # Drop unmapped IDs, keeping [] distinct from unrestricted None.
                        section["attendee_categories"] = [
                            category_id_map[str(category_id)]
                            for category_id in category_ids
                            if str(category_id) in category_id_map
                        ]
            session.add(
                TicketingSteps(
                    tenant_id=tenant_id,
                    popup_id=popup_id,
                    sales_flow_id=target_flow_id,
                    step_type=step.step_type,
                    title=step.title,
                    description=step.description,
                    order=step.order,
                    is_enabled=step.is_enabled,
                    allow_response_editing=step.allow_response_editing,
                    response_edit_deadline=step.response_edit_deadline,
                    protected=step.protected,
                    product_category=step.product_category,
                    template=step.template,
                    template_config=template_config,
                    watermark=step.watermark,
                    show_title=step.show_title,
                    show_watermark=step.show_watermark,
                    show_in_navbar=step.show_in_navbar,
                    emoji=step.emoji,
                )
            )
        session.commit()
        return len(source)

    def reorder_flow(
        self,
        session: Session,
        flow_id: uuid.UUID,
        step_ids: list[uuid.UUID],
    ) -> list[TicketingStepPublic]:
        """Set the order of every step of `flow_id` in one transaction.

        `step_ids` must name each of the flow's steps exactly once; step
        `step_ids[i]` gets `order = i`. The final order is validated as a
        whole, so intermediate states of a drag never matter.
        """
        steps = lock_flow_steps(session, flow_id)
        by_id = {step.id: step for step in steps}
        if len(step_ids) != len(set(step_ids)) or set(step_ids) != set(by_id):
            session.rollback()
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="step_ids must list every step of this sales flow exactly once",
            )
        ordered = [by_id[step_id] for step_id in step_ids]
        for index, step in enumerate(ordered):
            step.order = index
        try:
            validate_confirm_step_last(ordered)
        except HTTPException:
            session.rollback()
            raise
        for step in ordered:
            session.add(step)
        session.flush()
        # Snapshot while the flow lock is still held: once the commit releases
        # it, a waiting copy-to-flow may replace these rows, and refreshing
        # them afterwards would fail on a reorder that did succeed.
        result = [TicketingStepPublic.model_validate(step) for step in ordered]
        session.commit()
        return result


ticketing_steps_crud = TicketingStepsCRUD()
