import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import TypedDict

from loguru import logger
from sqlalchemy import DateTime, Text, and_, cast, delete, exists, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, func, select

from app.api.human.models import (
    HumanComment,
    HumanDirectorySettings,
    HumanEnrichmentFact,
    Humans,
)
from app.api.human.schemas import (
    HumanCreate,
    HumanDirectorySettingsUpdate,
    HumanEnrichmentFactCreate,
    HumanFilterCondition,
    HumanFilters,
    HumanProfileStats,
    HumanProfileStatsPerson,
    HumanProfileStatsPopup,
    HumanProfileStatsSharedEvent,
    HumanUpdate,
)
from app.api.product.schemas import CATEGORY_TICKET, TicketDuration
from app.api.shared.crud import BaseCRUD
from app.core.filters import build_filter_expression, escape_like
from app.core.logging import recipient_ref
from app.utils.email import email_equals, normalize_email


def _enriched_profile_is_missing():
    """Treat SQL NULL and JSON null as missing; empty objects remain present."""
    enriched_col = col(Humans.enriched_profile)
    return or_(
        enriched_col.is_(None),
        func.jsonb_typeof(enriched_col) == "null",
    )


def _human_condition_expression(condition: HumanFilterCondition):
    """Human-specific conditions; None delegates to the shared engine."""
    if condition.field == "enriched_profile":
        enriched_col = col(Humans.enriched_profile)
        missing = _enriched_profile_is_missing()
        if condition.op == "is_empty":
            return missing
        if condition.op == "not_empty":
            return ~missing
        # JSONB cast-to-text match; wildcards escaped so input matches literally.
        matches = cast(enriched_col, Text).ilike(
            f"%{escape_like(str(condition.value))}%", escape="\\"
        )
        if condition.op == "contains":
            return matches
        return or_(missing, ~matches)
    return None


def build_human_filter_expression(filters: HumanFilters):
    """Combine the filter group into one boolean expression (None when empty)."""
    return build_filter_expression(
        filters,
        Humans,
        condition_override=_human_condition_expression,
    )


class HardDeleteSummary(TypedDict):
    applications: int
    attendees: int
    payments: int
    attendee_products: int
    payment_products: int
    payment_installments: int
    application_snapshots: int
    carts: int
    group_memberships: int


class HumansCRUD(BaseCRUD[Humans, HumanCreate, HumanUpdate]):
    def __init__(self) -> None:
        super().__init__(Humans)

    def has_active_ticket(
        self, session: Session, human_id: uuid.UUID, popup_id: uuid.UUID
    ) -> bool:
        from app.api.attendee.models import AttendeeProducts, Attendees

        return (
            session.exec(
                select(AttendeeProducts.id)
                .join(Attendees, Attendees.id == AttendeeProducts.attendee_id)
                .where(
                    Attendees.human_id == human_id,
                    Attendees.popup_id == popup_id,
                    AttendeeProducts.attendee_id.is_not(None),
                    AttendeeProducts.product_category_snapshot == CATEGORY_TICKET,
                    AttendeeProducts.revoked_at.is_(None),
                )
                .limit(1)
            ).first()
            is not None
        )

    def get_directory_settings(
        self, session: Session, human: Humans, popup_id: uuid.UUID
    ) -> HumanDirectorySettings:
        from app.api.attendee.models import Attendees
        from app.api.attendee_category.models import AttendeeCategories

        attendee = session.exec(
            select(Attendees.id)
            .join(AttendeeCategories, Attendees.category_id == AttendeeCategories.id)
            .where(
                Attendees.popup_id == popup_id,
                Attendees.human_id == human.id,
                AttendeeCategories.directory_eligible.is_(True),
            )
            .limit(1)
        ).first()
        if attendee is None:
            raise ValueError("Human is not eligible for this popup directory")

        settings = session.exec(
            select(HumanDirectorySettings).where(
                HumanDirectorySettings.human_id == human.id,
                HumanDirectorySettings.popup_id == popup_id,
            )
        ).first()
        if settings is not None:
            return settings

        from app.api.popup.models import Popups

        popup = session.get(Popups, popup_id)
        if popup is None or popup.tenant_id != human.tenant_id:
            raise ValueError("Popup not found")
        return HumanDirectorySettings(
            tenant_id=human.tenant_id,
            human_id=human.id,
            popup_id=popup_id,
            listed=False,
            shared_fields=[],
        )

    def update_directory_settings(
        self,
        session: Session,
        human: Humans,
        popup_id: uuid.UUID,
        data: HumanDirectorySettingsUpdate,
    ) -> HumanDirectorySettings:
        settings = self.get_directory_settings(session, human, popup_id)
        from app.api.application.directory import directory_fields_for_popup
        from app.api.popup.models import Popups

        popup = session.get(Popups, popup_id)
        available = {
            field.get("id")
            for field in directory_fields_for_popup(popup)
            if isinstance(field, dict)
            and field.get("id")
            and field.get("shareable", True)
        }
        invalid = set(data.shared_fields) - available
        if invalid:
            raise ValueError("Shared fields must be enabled for the popup directory")
        settings.listed = data.listed
        settings.shared_fields = sorted(set(data.shared_fields))
        session.add(settings)
        session.commit()
        session.refresh(settings)
        return settings

    def find_or_create(
        self,
        session: Session,
        email: str,
        tenant_id: uuid.UUID,
        *,
        default_first_name: str | None = None,
        default_last_name: str | None = None,
    ) -> Humans:
        """Return the existing Human for (email, tenant_id) or create one.

        NEVER overwrites fields on an existing row. Uses INSERT ... ON CONFLICT
        DO NOTHING pattern to handle concurrent callers safely — the unique
        unique index uq_humans_lower_email_tenant_id guarantees exactly one row
        per case-insensitive email.
        If the session does not support advisory INSERT/IGNORE, falls back to
        catching IntegrityError then SELECTing the existing row.
        """
        email = normalize_email(email)
        # Fast path: try to find existing row first (most callers hit this)
        existing = session.exec(
            select(Humans).where(
                email_equals(Humans.email, email),
                Humans.tenant_id == tenant_id,
            )
        ).first()
        if existing is not None:
            return existing

        # Slow path: attempt INSERT; catch race on unique constraint
        new_human = Humans(
            id=uuid.uuid4(),
            email=email,
            tenant_id=tenant_id,
            first_name=default_first_name,
            last_name=default_last_name,
        )
        try:
            session.add(new_human)
            session.flush()
            session.refresh(new_human)
            session.commit()
            return new_human
        except IntegrityError:
            # Another concurrent caller won the race — roll back and fetch
            session.rollback()
            logger.info(
                "find_or_create: IntegrityError race on ({}, {}) — fetching existing row",
                recipient_ref(email),
                tenant_id,
            )
            existing = session.exec(
                select(Humans).where(
                    email_equals(Humans.email, email),
                    Humans.tenant_id == tenant_id,
                )
            ).first()
            if existing is None:
                raise RuntimeError(
                    f"find_or_create: could not find or create Human for ({email}, {tenant_id})"
                ) from None
            return existing

    def get_or_create_by_email(
        self,
        session: Session,
        email: str,
        tenant_id: uuid.UUID,
        *,
        default_first_name: str | None = None,
        default_last_name: str | None = None,
    ) -> Humans:
        """Flush-only variant of `find_or_create` for atomic admin batch flows.

        Identical lookup/insert semantics — NEVER overwrites existing fields —
        but does NOT commit, so the caller owns the transaction boundary
        (admin bulk grant rolls the entire batch back on any error).
        """
        email = normalize_email(email)
        existing = session.exec(
            select(Humans).where(
                email_equals(Humans.email, email),
                Humans.tenant_id == tenant_id,
            )
        ).first()
        if existing is not None:
            return existing

        new_human = Humans(
            id=uuid.uuid4(),
            email=email,
            tenant_id=tenant_id,
            first_name=default_first_name,
            last_name=default_last_name,
        )
        # SAVEPOINT so a concurrent unique-constraint race can be recovered
        # from without poisoning the outer transaction (which holds prior
        # Humans/Applications writes from the same batch).
        nested = session.begin_nested()
        try:
            session.add(new_human)
            session.flush()
            nested.commit()
        except IntegrityError:
            nested.rollback()
            logger.info(
                "get_or_create_by_email: IntegrityError race on ({}, {}) — fetching winner",
                recipient_ref(email),
                tenant_id,
            )
            existing = session.exec(
                select(Humans).where(
                    email_equals(Humans.email, email),
                    Humans.tenant_id == tenant_id,
                )
            ).first()
            if existing is None:
                raise
            return existing
        return new_human

    def get_by_email(
        self, session: Session, email: str, tenant_id: uuid.UUID | None = None
    ) -> Humans | None:
        statement = select(Humans).where(email_equals(Humans.email, email))
        if tenant_id:
            statement = statement.where(Humans.tenant_id == tenant_id)
        return session.exec(statement).first()

    def create_internal(
        self, session: Session, human_data: HumanCreate, tenant_id: uuid.UUID
    ) -> Humans:
        """Create a human with explicit tenant_id (for admin-created humans).

        After committing the new human row, runs the whitelist resolution hook
        best-effort (Design Decision 1g): looks up group_whitelisted_emails
        matching the new human's email and inserts group_members rows.
        Any failure in the hook is logged and swallowed — signup always succeeds.
        """
        db_obj = Humans(**human_data.model_dump(), tenant_id=tenant_id)
        session.add(db_obj)
        session.commit()
        session.refresh(db_obj)

        # Best-effort whitelist resolution — never blocks signup
        try:
            resolve_whitelist_memberships(session, db_obj)
        except Exception:
            logger.exception(
                "Whitelist resolution failed for human {} — signup continues",
                db_obj.id,
            )

        return db_obj

    def find_with_incomplete_application(
        self,
        session: Session,
        *,
        skip: int = 0,
        limit: int = 100,
        search: str | None = None,
        popup_id: uuid.UUID | None = None,
        filters: HumanFilters | None = None,
    ) -> tuple[list[Humans], int]:
        """Find humans with at least one draft application.

        If popup_id is provided, only draft applications for that popup are considered.
        ``filters`` is a validated HumanFilters group ANDed with the rest.
        """
        from app.api.application.models import Applications

        has_draft_application = exists().where(
            Applications.human_id == Humans.id,
            Applications.status == "draft",
        )

        if popup_id:
            has_draft_application = has_draft_application.where(
                Applications.popup_id == popup_id
            )

        statement = select(Humans).where(has_draft_application)

        if filters is not None:
            filter_expression = build_human_filter_expression(filters)
            if filter_expression is not None:
                statement = statement.where(filter_expression)

        if search:
            search_term = f"%{search}%"
            statement = statement.where(
                or_(
                    col(Humans.first_name).ilike(search_term),
                    col(Humans.last_name).ilike(search_term),
                    col(Humans.email).ilike(search_term),
                )
            )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        results = list(session.exec(statement.offset(skip).limit(limit)).all())
        return results, total

    def find_filtered(
        self,
        session: Session,
        *,
        skip: int = 0,
        limit: int = 100,
        search: str | None = None,
        email: str | None = None,
        telegram: str | None = None,
        gender: str | None = None,
        age: str | None = None,
        residence: str | None = None,
        rating: str | None = None,
        has_enriched_profile: bool | None = None,
        enrichment_query: str | None = None,
        filters: HumanFilters | None = None,
    ) -> tuple[list[Humans], int]:
        """List humans with optional per-field filters (backoffice).

        ``search`` matches name/email broadly. The per-field args narrow the
        result further and are AND-combined: ``email``/``telegram``/``residence``
        match as case-insensitive substrings, while ``gender``/``age``/``rating``
        match the whole value case-insensitively (so "male" doesn't also match
        "female").

        Rich Profiles filters: ``has_enriched_profile`` keeps only humans that
        do (True) or do not (False) have a curated ``enriched_profile``;
        ``enrichment_query`` matches a substring anywhere inside that JSONB
        (headline, bio, org, role, tags, interests, topics…) by casting it to
        text — handy for finding everyone tagged "AI" or based in a city.

        ``filters`` is a validated HumanFilters group compiled to one boolean
        expression and ANDed with the legacy params above.
        """
        statement = select(Humans)

        if filters is not None:
            filter_expression = build_human_filter_expression(filters)
            if filter_expression is not None:
                statement = statement.where(filter_expression)

        if search:
            term = f"%{search}%"
            statement = statement.where(
                or_(
                    col(Humans.first_name).ilike(term),
                    col(Humans.last_name).ilike(term),
                    col(Humans.email).ilike(term),
                )
            )

        for column, value in (
            (Humans.email, email),
            (Humans.telegram, telegram),
            (Humans.residence, residence),
        ):
            if value:
                statement = statement.where(col(column).ilike(f"%{value}%"))

        for column, value in (
            (Humans.gender, gender),
            (Humans.age, age),
            (Humans.rating, rating),
        ):
            if value:
                statement = statement.where(col(column).ilike(value))

        if has_enriched_profile is not None:
            missing = _enriched_profile_is_missing()
            statement = statement.where(~missing if has_enriched_profile else missing)

        if enrichment_query:
            # Cast the JSONB to text and substring-match. Only humans with a
            # non-null enriched_profile can match (NULL::text stays NULL).
            statement = statement.where(
                cast(col(Humans.enriched_profile), Text).ilike(f"%{enrichment_query}%")
            )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        results = list(session.exec(statement.offset(skip).limit(limit)).all())
        return results, total

    def get_profile_stats(
        self, session: Session, human_id: uuid.UUID
    ) -> HumanProfileStats:
        """Aggregate popups history + total_days for a human's profile page.

        A popup counts as attended when the human directly owns an active
        allocated ticket unit. Ticket duration remains capped at the popup
        duration when known.

        Event stats count RSVPs: see ``_counts_as_attended``.
        """
        from app.api.attendee.models import AttendeeProducts, Attendees
        from app.api.event.models import Events
        from app.api.event.schemas import EventStatus
        from app.api.event_participant.models import EventParticipants
        from app.api.popup.models import Popups

        main_attendees = list(
            session.exec(
                select(Attendees)
                .where(Attendees.human_id == human_id)
                .options(
                    selectinload(Attendees.popup),  # type: ignore[arg-type]
                    selectinload(Attendees.attendee_products).selectinload(  # type: ignore[arg-type]
                        AttendeeProducts.product  # ty: ignore[invalid-argument-type]
                    ),
                )
            ).all()
        )

        from app.api.event_settings.crud import event_settings_crud

        timezones = event_settings_crud.get_popup_timezones(
            session, (a.popup_id for a in main_attendees if a.popup_id)
        )
        per_popup: dict[uuid.UUID, HumanProfileStatsPopup] = {}
        for attendee in main_attendees:
            popup: Popups | None = attendee.popup
            if popup is None:
                continue
            popup_days = _popup_duration_days(popup)
            days = _days_for_attendee(attendee, popup_days)
            existing = per_popup.get(popup.id)
            if existing is None or days > existing.total_days:
                per_popup[popup.id] = HumanProfileStatsPopup(
                    popup_id=popup.id,
                    popup_name=popup.name,
                    start_date=popup.start_date,
                    end_date=popup.end_date,
                    timezone=timezones.get(popup.id, "UTC"),
                    location=popup.location,
                    image_url=popup.image_url,
                    total_days=days,
                )

        popups = list(per_popup.values())
        total_days = sum(p.total_days for p in popups)

        attended = _counts_as_attended(datetime.now(UTC))
        own_attendance = list(
            session.exec(
                select(EventParticipants, Events)
                .join(Events, Events.id == EventParticipants.event_id)
                .where(
                    EventParticipants.profile_id == human_id,
                    attended,
                    Events.status == EventStatus.PUBLISHED,
                    or_(Events.host_id.is_(None), Events.host_id != human_id),
                )
            ).all()
        )
        own_occurrences = {
            (participant.event_id, participant.occurrence_start)
            for participant, _event in own_attendance
        }
        own_event_details = {
            (participant.event_id, participant.occurrence_start): (
                HumanProfileStatsSharedEvent(
                    event_id=event.id,
                    title=event.title,
                    start_time=participant.occurrence_start or event.start_time,
                    timezone=event.timezone,
                )
            )
            for participant, event in own_attendance
        }
        theme_counts = Counter(
            tag
            for _participant, event in own_attendance
            for tag in set(event.tags or [])
        )
        top_event_theme = (
            min(theme_counts, key=lambda tag: (-theme_counts[tag], tag.casefold()))
            if theme_counts
            else None
        )
        hosted_events = list(
            session.exec(
                select(Events).where(
                    Events.host_id == human_id,
                    Events.status == EventStatus.PUBLISHED,
                )
            ).all()
        )
        shared_counts: dict[uuid.UUID, set[tuple]] = {}
        hosted_attendance_counts: dict[uuid.UUID, set[tuple]] = {}
        event_ids = {participant.event_id for participant, _event in own_attendance}
        hosted_event_ids = {event.id for event in hosted_events}
        candidate_ids = event_ids | hosted_event_ids
        if candidate_ids:
            participants = session.exec(
                select(EventParticipants)
                .join(Events, Events.id == EventParticipants.event_id)
                .where(
                    EventParticipants.event_id.in_(candidate_ids),
                    attended,
                    EventParticipants.profile_id != human_id,
                    or_(
                        Events.host_id.is_(None),
                        EventParticipants.profile_id != Events.host_id,
                    ),
                )
            ).all()
            for participant in participants:
                occurrence_key = (participant.event_id, participant.occurrence_start)
                if occurrence_key in own_occurrences:
                    shared_counts.setdefault(participant.profile_id, set()).add(
                        occurrence_key
                    )
                if participant.event_id in hosted_event_ids:
                    hosted_attendance_counts.setdefault(
                        participant.profile_id, set()
                    ).add(occurrence_key)

        ranked_ids = set(shared_counts) | set(hosted_attendance_counts)
        people = (
            session.exec(select(Humans).where(Humans.id.in_(ranked_ids))).all()
            if ranked_ids
            else []
        )
        names = {
            person.id: " ".join(
                part for part in (person.first_name, person.last_name) if part
            )
            for person in people
        }
        picture_urls = {person.id: person.picture_url for person in people}

        def ranked_people(
            counts: dict[uuid.UUID, set[tuple]],
            *,
            include_shared_events: bool = False,
        ) -> list[HumanProfileStatsPerson]:
            return [
                HumanProfileStatsPerson(
                    human_id=person_id,
                    name=names[person_id] or "Unknown",
                    picture_url=picture_urls[person_id],
                    event_count=len(occurrences),
                    shared_events=(
                        sorted(
                            (own_event_details[key] for key in occurrences),
                            key=lambda item: (item.start_time, item.title),
                            reverse=True,
                        )
                        if include_shared_events
                        else []
                    ),
                )
                for person_id, occurrences in sorted(
                    counts.items(), key=lambda item: (-len(item[1]), str(item[0]))
                )[:5]
                if person_id in names
            ]

        return HumanProfileStats(
            popups=popups,
            total_days=total_days,
            events_attended=len(own_occurrences),
            events_hosted=len({event.id for event in hosted_events}),
            hosted_attendees_count=len(hosted_attendance_counts),
            top_event_theme=top_event_theme,
            most_shared_attendees=ranked_people(
                shared_counts, include_shared_events=True
            ),
            most_active_attendees_of_hosted_events=ranked_people(
                hosted_attendance_counts
            ),
        )

    def hard_delete_cascade(
        self, session: Session, human_id: uuid.UUID
    ) -> HardDeleteSummary:
        """Permanently delete a Human and every row reachable from them.

        Runs as a single transaction. Iterates from leaves up to roots so each
        DELETE leaves no dangling RESTRICT FKs. The human's leader/member rows
        are removed, but the groups themselves (admin-managed, shared) are left
        intact.
        """
        from app.api.application.models import Applications, ApplicationSnapshots
        from app.api.attendee.models import AttendeeProducts, Attendees
        from app.api.cart.models import Carts
        from app.api.group.models import (
            GroupLeaders,
            GroupMembers,
        )
        from app.api.payment.models import (
            PaymentInstallments,
            PaymentProducts,
            PaymentRecipients,
            Payments,
        )

        application_ids = list(
            session.exec(
                select(Applications.id).where(Applications.human_id == human_id)
            ).all()
        )
        attendee_conds = [
            Attendees.human_id == human_id,
            Attendees.managed_by_human_id == human_id,
        ]
        if application_ids:
            attendee_conds.append(col(Attendees.application_id).in_(application_ids))
        attendee_ids = list(
            session.exec(select(Attendees.id).where(or_(*attendee_conds))).all()
        )
        payment_conds = [Payments.buyer_human_id == human_id]
        if application_ids:
            payment_conds.append(col(Payments.application_id).in_(application_ids))
        if attendee_ids:
            payment_conds.append(
                Payments.id.in_(
                    select(PaymentProducts.payment_id)
                    .join(Payments, Payments.id == PaymentProducts.payment_id)
                    .where(
                        col(Payments.application_id).is_(None),
                        col(Payments.buyer_human_id).is_(None),
                        col(PaymentProducts.attendee_id).in_(attendee_ids),
                    )
                )
            )
        payment_ids = list(
            session.exec(select(Payments.id).where(or_(*payment_conds))).all()
        )
        payment_product_ids = (
            list(
                session.exec(
                    select(PaymentProducts.id).where(
                        col(PaymentProducts.payment_id).in_(payment_ids)
                    )
                ).all()
            )
            if payment_ids
            else []
        )
        summary: HardDeleteSummary = {
            "applications": len(application_ids),
            "attendees": len(attendee_ids),
            "payments": len(payment_ids),
            "attendee_products": 0,
            "payment_products": 0,
            "payment_installments": 0,
            "application_snapshots": 0,
            "carts": 0,
            "group_memberships": 0,
        }

        try:
            if attendee_ids or payment_ids or payment_product_ids:
                conds = []
                if attendee_ids:
                    conds.append(col(AttendeeProducts.attendee_id).in_(attendee_ids))
                if payment_ids:
                    conds.append(col(AttendeeProducts.payment_id).in_(payment_ids))
                if payment_product_ids:
                    conds.append(
                        col(AttendeeProducts.payment_product_id).in_(
                            payment_product_ids
                        )
                    )
                result = session.execute(delete(AttendeeProducts).where(or_(*conds)))
                summary["attendee_products"] = result.rowcount or 0

            if payment_ids:
                result = session.execute(
                    delete(PaymentProducts).where(
                        col(PaymentProducts.payment_id).in_(payment_ids)
                    )
                )
                summary["payment_products"] = result.rowcount or 0

            if attendee_ids:
                session.execute(
                    update(PaymentProducts)
                    .where(col(PaymentProducts.attendee_id).in_(attendee_ids))
                    .values(attendee_id=None)
                )

            if payment_ids:
                result = session.execute(
                    delete(PaymentInstallments).where(
                        col(PaymentInstallments.payment_id).in_(payment_ids)
                    )
                )
                summary["payment_installments"] = result.rowcount or 0

            # check_ins.attendee_product_id has ON DELETE CASCADE in the DB,
            # so they are removed automatically when attendee_products go away.

            if payment_ids:
                session.execute(
                    delete(PaymentRecipients).where(
                        col(PaymentRecipients.payment_id).in_(payment_ids)
                    )
                )
                session.execute(
                    delete(Payments).where(col(Payments.id).in_(payment_ids))
                )

            # Recipient rows are immutable financial snapshots owned by their
            # payment. Retain snapshots from other buyers, but remove nullable
            # live identity links before deleting this Human and their attendees.
            session.execute(
                update(PaymentRecipients)
                .where(PaymentRecipients.human_id == human_id)
                .values(human_id=None)
            )
            if attendee_ids:
                session.execute(
                    update(PaymentRecipients)
                    .where(
                        col(PaymentRecipients.existing_attendee_id).in_(attendee_ids)
                    )
                    .values(existing_attendee_id=None)
                )
                session.execute(
                    update(PaymentRecipients)
                    .where(col(PaymentRecipients.attendee_id).in_(attendee_ids))
                    .values(attendee_id=None)
                )

            if attendee_ids:
                session.execute(
                    delete(Attendees).where(col(Attendees.id).in_(attendee_ids))
                )

            if application_ids:
                result = session.execute(
                    delete(ApplicationSnapshots).where(
                        col(ApplicationSnapshots.application_id).in_(application_ids)
                    )
                )
                summary["application_snapshots"] = result.rowcount or 0
                # application_reviews cascades via ON DELETE CASCADE
                session.execute(
                    delete(Applications).where(
                        col(Applications.id).in_(application_ids)
                    )
                )

            gm_result = session.execute(
                delete(GroupMembers).where(GroupMembers.human_id == human_id)
            )
            gl_result = session.execute(
                delete(GroupLeaders).where(GroupLeaders.human_id == human_id)
            )
            summary["group_memberships"] = (gm_result.rowcount or 0) + (
                gl_result.rowcount or 0
            )

            result = session.execute(delete(Carts).where(Carts.human_id == human_id))
            summary["carts"] = result.rowcount or 0

            # api_keys, event_invitations, event_hidden_by_human cascade via DB
            session.execute(delete(Humans).where(Humans.id == human_id))
            session.commit()
        except Exception:
            session.rollback()
            raise

        logger.info("hard_delete_cascade: human {} purged — {}", human_id, summary)
        return summary

    def list_comments(
        self, session: Session, human_id: uuid.UUID
    ) -> list[HumanComment]:
        """Return a human's non-deleted comments, oldest first."""
        statement = (
            select(HumanComment)
            .where(
                HumanComment.human_id == human_id,
                col(HumanComment.deleted_at).is_(None),
            )
            .order_by(col(HumanComment.created_at).asc())
        )
        return list(session.exec(statement).all())

    def count_active_comments_by_humans(
        self, session: Session, human_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, int]:
        """Return a map of human_id -> non-deleted comment count.

        Single grouped query so callers listing many humans avoid N+1.
        """
        if not human_ids:
            return {}
        statement = (
            select(HumanComment.human_id, func.count())
            .where(
                col(HumanComment.human_id).in_(human_ids),
                col(HumanComment.deleted_at).is_(None),
            )
            .group_by(col(HumanComment.human_id))
        )
        return dict(session.exec(statement).all())

    def list_enrichment_facts(
        self, session: Session, human_id: uuid.UUID
    ) -> list[HumanEnrichmentFact]:
        """Return a human's enrichment facts (provenance bitácora), newest first."""
        statement = (
            select(HumanEnrichmentFact)
            .where(HumanEnrichmentFact.human_id == human_id)
            .order_by(col(HumanEnrichmentFact.created_at).desc())
        )
        return list(session.exec(statement).all())

    def create_enrichment_fact(
        self,
        session: Session,
        human_id: uuid.UUID,
        fact_in: HumanEnrichmentFactCreate,
    ) -> HumanEnrichmentFact:
        """Append one atomic provenance fact extracted by the enrichment agent.

        Append-only: facts are never updated, a newer fact supersedes an older
        one. The curated ``humans.enriched_profile`` is updated separately (via
        the human PATCH endpoint) from the accumulated facts.
        """
        fact = HumanEnrichmentFact(
            human_id=human_id,
            field=fact_in.field,
            value=fact_in.value,
            source=fact_in.source.value,
            source_label=fact_in.source_label,
            evidence=fact_in.evidence,
            confidence=fact_in.confidence,
            raw=fact_in.raw,
        )
        session.add(fact)
        session.commit()
        session.refresh(fact)
        return fact


def _counts_as_attended(now: datetime):
    """SQL condition: this participation counts as attending, for profile stats.

    An RSVP counts once its occurrence has ended, whether or not the event
    takes attendance, unless that date was removed from its series: skipping a
    date leaves its RSVPs registered. A check-in counts right away, with or
    without an RSVP.
    Requires ``Events`` joined to ``EventParticipants``.
    """
    from app.api.event.models import Events
    from app.api.event_participant.models import EventParticipants
    from app.api.event_participant.schemas import ParticipantStatus

    # A recurring master's times describe its first instance only, so its
    # duration is carried onto the occurrence.
    occurrence_end = func.coalesce(
        EventParticipants.occurrence_start, Events.start_time
    ) + (col(Events.end_time) - col(Events.start_time))
    exdate = func.jsonb_array_elements_text(
        col(Events.recurrence_exdates)
    ).column_valued("exdate")
    date_removed = (
        select(1)
        .where(
            cast(exdate, DateTime(timezone=True))
            == col(EventParticipants.occurrence_start)
        )
        .correlate(Events, EventParticipants)
        .exists()
    )
    return or_(
        col(EventParticipants.status) == ParticipantStatus.CHECKED_IN,
        and_(
            col(EventParticipants.status) == ParticipantStatus.REGISTERED,
            occurrence_end <= now,
            ~date_removed,
        ),
    )


def _popup_duration_days(popup) -> int | None:  # noqa: ANN001
    if popup.start_date is None or popup.end_date is None:
        return None
    delta = popup.end_date - popup.start_date
    return max(delta.days + 1, 0)


def _days_for_attendee(attendee, popup_days: int | None) -> int:  # noqa: ANN001
    """Sum days from active ticket units, capped at the popup duration."""
    total = 0
    has_full = False
    for ap in attendee.attendee_products:
        if (
            ap.attendee_id is None
            or ap.revoked_at is not None
            or ap.product_category_snapshot != CATEGORY_TICKET
        ):
            continue
        product = ap.product
        if product is None:
            continue
        duration = product.duration_type
        if duration == TicketDuration.FULL:
            has_full = True
            break
        if duration == TicketDuration.MONTH:
            total += 30
        elif duration == TicketDuration.WEEK:
            total += 7
        elif duration == TicketDuration.DAY:
            total += 1
    if has_full and popup_days is not None:
        return popup_days
    if popup_days is not None:
        return min(total, popup_days)
    return total


humans_crud = HumansCRUD()


def resolve_whitelist_memberships(session: Session, human: Humans) -> None:
    """Add a newly created human to all groups that whitelisted their email.

    Best-effort — caller must wrap in try/except and never let exceptions
    propagate to the HTTP layer.  Idempotent: INSERT ... ON CONFLICT DO NOTHING
    semantics via a check-before-insert guard so re-running is a no-op.

    Design Decision 1g:
    - Lookup group_whitelisted_emails case-insensitively by human.email
    - For each matching group, insert into group_members if not already present
      and the group is below its max_members cap.
    - Never touches applications — M:N membership only
    """
    from sqlalchemy import func
    from sqlmodel import select as _select

    from app.api.group.models import GroupMembers, Groups, GroupWhitelistedEmails

    email_lower = human.email.lower()

    matching_wl_rows = session.exec(
        _select(GroupWhitelistedEmails).where(
            func.lower(GroupWhitelistedEmails.email) == email_lower
        )
    ).all()

    added = False
    for wl in matching_wl_rows:
        # Idempotency: skip if already a member
        existing = session.exec(
            _select(GroupMembers).where(
                GroupMembers.group_id == wl.group_id,
                GroupMembers.human_id == human.id,
            )
        ).first()
        if existing:
            continue

        # Cap check: skip if the group is already full
        group = session.exec(_select(Groups).where(Groups.id == wl.group_id)).first()
        if group is not None and group.max_members is not None:
            current_count = session.exec(
                _select(func.count(GroupMembers.human_id)).where(
                    GroupMembers.group_id == wl.group_id
                )
            ).one()
            if current_count >= group.max_members:
                continue

        member_row = GroupMembers(
            tenant_id=wl.tenant_id,
            group_id=wl.group_id,
            human_id=human.id,
        )
        session.add(member_row)
        added = True

    if added:
        session.commit()
