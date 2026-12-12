import secrets
from datetime import datetime
from typing import Any

from sqlalchemy import and_, case
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.api.popup.models import Popups
from app.api.popup.schemas import PopupCreate, PopupStatus, PopupUpdate
from app.api.shared.crud import BaseCRUD
from app.utils.calendar_date import has_gathering_ended, today_in


class PopupsCRUD(BaseCRUD[Popups, PopupCreate, PopupUpdate]):
    def __init__(self) -> None:
        super().__init__(Popups)

    def get_by_slug(self, session: Session, slug: str) -> Popups | None:
        return self.get_by_field(session, "slug", slug)

    def create(self, session: Session, obj_in: PopupCreate) -> Popups:
        """Create a popup, event settings and sales defaults in one transaction."""
        from app.api.approval_strategy.crud import approval_strategies_crud
        from app.api.approval_strategy.schemas import ApprovalStrategyCreate
        from app.api.event_settings.crud import event_settings_crud
        from app.api.sales_flow.crud import sales_flows_crud

        popup = self.model(**obj_in.model_dump())

        # Auto-provision the open_checkout_signing_secret when not explicitly set.
        # This CRUD hook (not a model default) ensures every new popup is immediately
        # capable of signing cart restore tokens and return-release proofs.
        # Uses secrets.token_urlsafe(32) for 256-bit URL-safe randomness.
        if popup.open_checkout_signing_secret is None:
            popup.open_checkout_signing_secret = secrets.token_urlsafe(32)

        session.add(popup)
        session.flush()  # Get the popup id without committing

        event_settings_crud.create_for_popup(
            session, popup_id=popup.id, tenant_id=popup.tenant_id
        )

        # sdd/sales-flows task 5.0: new popups receive a compatibility default
        # sales flow. Mirrors the slice-2 backfill behavior for pre-existing
        # popups. Class B columns stay NULL (D1).
        # Seeded from the creation request rather than from the column it was
        # written to. What the organiser chose here is a decision about the
        # first door, and the flow is where that decision lives from now on.
        sales_flows_crud.provision_default_flow(
            session,
            popup_id=popup.id,
            tenant_id=popup.tenant_id,
            sale_type=obj_in.sale_type.value,
        )
        approval_strategies_crud.create_for_popup(
            session,
            popup_id=popup.id,
            tenant_id=popup.tenant_id,
            strategy_in=ApprovalStrategyCreate(),
            commit=False,
        )

        session.commit()
        session.refresh(popup)
        return popup

    def update(
        self,
        session: Session,
        db_obj: Popups,
        obj_in: PopupUpdate,
        *,
        commit: bool = True,
    ) -> Popups:
        """Update a popup, optionally leaving commit ownership to the route."""
        update_data = obj_in.model_dump(exclude_unset=True)
        for field, value in update_data.items():
            setattr(db_obj, field, value)

        session.add(db_obj)
        if commit:
            session.commit()
            session.refresh(db_obj)
        else:
            session.flush()
        return db_obj

    def _apply_sorting(
        self,
        statement: Any,
        sort_by: str | None = None,
        sort_order: str = "desc",
    ) -> Any:
        if sort_by:
            return super()._apply_sorting(statement, sort_by, sort_order)
        active_first = case(
            (Popups.status == PopupStatus.active, 0),  # ty: ignore[invalid-argument-type]
            else_=1,
        )
        return statement.order_by(
            active_first,
            Popups.start_date.desc().nulls_last(),  # type: ignore[attr-defined]
        )

    def list_with_checkin_pass_enabled(self, session: Session) -> list[Popups]:
        """Return popups that have the scheduled check-in pass email enabled.

        Filters by ``checkin_pass_lead_days IS NOT NULL`` and ``start_date IS
        NOT NULL`` — both are required for the dispatcher's window check.
        Eager-loads ``tenant`` so callers can read sender_email / sender_name
        per popup without a follow-up query.

        Window logic (current vs. due) lives in the calling service so this
        method stays a pure DB read.
        """
        statement = (
            select(Popups)
            .where(
                Popups.checkin_pass_lead_days.is_not(None),  # type: ignore[union-attr]
                Popups.start_date.is_not(None),  # type: ignore[union-attr]
            )
            .options(selectinload(Popups.tenant))  # type: ignore[arg-type]
        )
        return list(session.exec(statement).all())

    def list_active_past_end_date(
        self, session: Session, now: datetime
    ) -> list[Popups]:
        """Active popups whose end_date is over — due to transition to ended.

        ``end_date`` is an inclusive calendar day in the gathering's own
        timezone (its event settings; UTC when it has none): the popup is past
        it only once that whole local day is over, matching
        ``app.utils.calendar_date.has_gathering_ended``.

        One query joins each popup's timezone (scoped to the popup's own
        tenant). It pre-filters on ``end_date <= today in UTC``: no timezone is
        a full day ahead of UTC, so a popup with a later end date cannot be
        over anywhere yet. The exact per-timezone check runs in Python, so a
        timezone name Postgres might not know cannot fail the whole job.
        """
        from app.api.event_settings.models import EventSettings

        statement = (
            select(Popups, EventSettings.timezone)
            .outerjoin(
                EventSettings,
                and_(
                    EventSettings.popup_id == Popups.id,  # type: ignore[arg-type]
                    EventSettings.tenant_id == Popups.tenant_id,  # type: ignore[arg-type]
                ),
            )
            .where(
                Popups.status == PopupStatus.active,
                Popups.end_date.is_not(None),  # type: ignore[union-attr]
                Popups.end_date <= today_in(None, now),  # type: ignore[operator]
            )
        )
        return [
            popup
            for popup, timezone in session.exec(statement).all()
            if has_gathering_ended(popup.end_date, now, timezone)
        ]


popups_crud = PopupsCRUD()
