import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException, status
from loguru import logger
from sqlalchemy import and_, desc, not_, or_, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import selectinload
from sqlmodel import Session, func, select

from app.api.application.models import Applications
from app.api.audit_log.actor import AuditActor, actor_from_system
from app.api.audit_log.constants import AuditAction, AuditEntityType
from app.api.audit_log.crud import audit_logs_crud
from app.api.human.models import Humans
from app.api.payment.fee_approval import ApplicationFeeAlreadyPaidError

if TYPE_CHECKING:
    from app.api.checkout.schemas import (
        CheckoutPreviewRequest,
        CheckoutPreviewResponse,
        OpenTicketingPurchaseCreate,
    )
    from app.api.form_field.models import FormFields
    from app.api.form_section.models import FormSections
    from app.api.human.models import Humans
    from app.api.human.schemas import HumanPublic
    from app.api.popup.models import Popups
    from app.api.sales_flow.models import SalesFlows
    from app.api.tenant.models import Tenants
from app.api.accommodation import payments as accommodation_payments
from app.api.accommodation.constants import PRODUCT_MANAGED_BY_ACCOMMODATION
from app.api.application.schemas import ApplicationStatus, ScholarshipStatus
from app.api.attendee.crud import attendees_crud, generate_check_in_code
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.attendee.validation import validate_required_fields
from app.api.attendee_category.models import AttendeeCategories
from app.api.coupon.crud import coupons_crud
from app.api.human.crud import humans_crud
from app.api.payment.models import (
    PaymentProducts,
    PaymentRecipients,
    Payments,
    is_simplefi_plan,
)
from app.api.payment.schemas import (
    PaymentCreate,
    PaymentFilter,
    PaymentFilters,
    PaymentPreview,
    PaymentProductRequest,
    PaymentRecipientRequest,
    PaymentSource,
    PaymentStatus,
    PaymentType,
    PaymentUpdate,
)
from app.api.product.models import Products
from app.api.product.product_state import ProductSaleState, derive_product_state
from app.api.shared.crud import BaseCRUD
from app.core.filters import build_filter_expression
from app.services.restrictions.offering import flow_product_recipient_category_ids
from app.utils.checkout_signing import (
    append_query_params,
    build_signed_redirect_url,
    build_thank_you_payload,
    build_unsigned_redirect_url,
    verify_cart_restore_token,
)

# Decimal precision for money calculations
MONEY_PRECISION = Decimal("0.01")


def _schedule_committed_webhooks(session: Session, payment: Payments) -> None:
    try:
        from app.services.outbound_webhooks import schedule_payment_approved

        schedule_payment_approved(session, payment, datetime.now(UTC))
    except Exception as exc:
        if isinstance(exc, SQLAlchemyError):
            # The approval has committed; clear any aborted read transaction so
            # callers can still read and return the approved payment.
            session.rollback()
        logger.warning("Could not schedule payment webhooks: {}", type(exc).__name__)


def _classify_product_unit(line: PaymentProducts) -> str | None:
    """Classify immutable line evidence without fulfillment configuration."""
    if (
        line.product_category.lower() == "ticket"
        or getattr(line, "attendee_id", None) is not None
        or getattr(line, "payment_recipient_id", None) is not None
    ):
        return "attendee"
    if line.requires_check_in_snapshot is True:
        return "ownerless"
    return None


def _payment_filter_override(condition: Any) -> Any | None:
    """Compile filters backed by immutable payment-product snapshots."""
    if condition.field not in {"product_id", "product_category"}:
        return None

    line = select(PaymentProducts.id).where(PaymentProducts.payment_id == Payments.id)
    if condition.field == "product_id":
        line = line.where(PaymentProducts.product_id == condition.uuid_value)
    elif condition.value == "other":
        line = line.where(
            not_(
                PaymentProducts.product_category.in_(
                    ("ticket", "housing", "merch", "patreon")
                )
            )
        )
    else:
        category = {
            "ticket": "ticket",
            "housing": "housing",
            "merch": "merch",
            "patreon": "patreon",
        }[str(condition.value)]
        line = line.where(PaymentProducts.product_category == category)

    exists = line.exists()
    return ~exists if condition.op == "neq" else exists


class ReleaseResult:
    """Result of a release-on-return operation.

    released=True: a PENDING payment was cancelled and all holds freed.
    released=False: no action taken (invalid proof, no PENDING, flag off).
    """

    __slots__ = ("released",)

    def __init__(self, *, released: bool) -> None:
        self.released = released


def adjust_application_credit(
    session: Session,
    application: Applications,
    delta: Decimal,
    *,
    kind: str,
    source: str,
    actor: AuditActor,
    payment: "Payments | None" = None,
    note: str | None = None,
) -> Decimal:
    """Single mutation point for application.credit.

    Atomically applies the signed delta to the application's credit balance
    AND stages one audit_logs entry in the same transaction (no commit —
    mirrors audit_logs_crud.record contract; caller owns the commit).

    Rules:
    - delta > 0: grant or restore (increases balance)
    - delta < 0: debit (decreases balance; raises ValueError if result < 0)
    - delta == 0: no-op (no write, no audit entry)

    Returns the new balance.
    """
    current = Decimal(str(application.credit)) if application.credit else Decimal("0")
    new = current + delta

    if delta == Decimal("0"):
        return current

    if new < Decimal("0"):
        raise ValueError(
            f"Credit debit of {delta} would drive balance negative "
            f"(current={current}). Debit must not exceed the available balance."
        )

    application.credit = new
    session.add(application)

    # Resolve the human label for the audit entry.
    human_label: str | None = None
    if application.human_id:
        human = session.get(Humans, application.human_id)
        if human is not None:
            first = getattr(human, "first_name", None) or ""
            last = getattr(human, "last_name", None) or ""
            human_label = f"{first} {last}".strip() or getattr(human, "email", None)

    details: dict[str, Any] = {
        "application_id": str(application.id),
        "amount": str(delta),
        "balance_after": str(new),
        "source": source,
        "payment_id": str(payment.id) if payment else None,
        "note": note,
    }

    audit_logs_crud.record(
        session,
        tenant_id=application.tenant_id,
        actor=actor,
        action=kind,
        entity_type=AuditEntityType.HUMAN,
        entity_id=application.human_id,
        entity_label=human_label,
        popup_id=application.popup_id,
        details=details,
    )

    return new


def _build_purchase_thank_you_payload(
    popup: "Popups",
    payment: Payments,
    obj: "OpenTicketingPurchaseCreate",
    products_map: "dict[uuid.UUID, Products]",
    *,
    issued_at: str,
    exp: int,
) -> dict:
    """Order snapshot at creation time — quoted total and items, no provider
    choices (installment count / payment method are chosen later on SimpleFi)."""
    items = [
        {
            "title": products_map[line.product_id].name,
            "qty": line.quantity,
            "price": float(products_map[line.product_id].price),
        }
        for line in obj.products
    ]
    return build_thank_you_payload(
        order_id=str(payment.id),
        first_name=obj.buyer.first_name,
        email=obj.buyer.email,
        items=items,
        amount_total=float(payment.amount),
        currency=popup.currency,
        issued_at=issued_at,
        exp=exp,
    )


def _resolve_open_checkout_success_url(
    flow: "SalesFlows | None",
    internal_thank_you_url: str,
    payload: dict,
    *,
    locale: str,
) -> str:
    """Resolve where a successful open-checkout buyer lands.

    The landing page belongs to the flow the buyer came through, not to the
    popup: two flows selling the same event can hand their buyers to two
    different pages, which is the whole point of separating them. Every flow
    carries its own copy of what the popup used to answer (`d4f1a72e9c85`).

    A custom success URL overrides the portal thank-you: signed with the
    order payload when a signing secret is set (external page verifies it),
    plain otherwise. A ``{locale}`` placeholder in the custom URL is replaced
    with the checkout language (e.g. ``.../{locale}/gracias`` → ``.../es/gracias``).
    With no custom URL, the buyer stays on the portal thank-you, which carries
    the order data unsigned so it can render the summary (our own page — no HMAC
    needed).

    The checkout language is always forwarded as a ``lang`` query param —
    external and internal alike — outside the signed payload, so the landing
    page can render in the buyer's language without touching HMAC verification.
    """
    from app.api.sales_flow.resolver import build_effective_config  # noqa: PLC0415

    config = build_effective_config(flow) if flow is not None else None
    custom = config.open_checkout_success_url if config else None
    if custom:
        custom = custom.replace("{locale}", locale)
        custom = append_query_params(custom, [("lang", locale)])
        secret = config.open_checkout_signing_secret if config else None
        return build_signed_redirect_url(custom, payload, secret) if secret else custom
    internal = append_query_params(internal_thank_you_url, [("lang", locale)])
    return build_unsigned_redirect_url(internal, payload)


def _resolve_open_checkout_cancel_url(
    flow: "SalesFlows", portal_base: str, popup: "Popups", *, locale: str
) -> str:
    """Return to the same sales flow, unless it explicitly overrides cancellation.

    Always use the canonical flow link, including on checkout-landing domains:
    their root rewrites to the default `checkout` flow, not necessarily this one.
    Keeping the flow also restores the correct flow-scoped cart on return.
    """
    from app.api.sales_flow.resolver import build_effective_config  # noqa: PLC0415

    custom = build_effective_config(flow).open_checkout_cancel_url
    if custom:
        return custom
    return append_query_params(
        f"{portal_base}/checkout/{popup.slug}/{flow.slug}",
        [("cancelled", "1"), ("lang", locale)],
    )


def _internal_open_checkout_thank_you_url(
    portal_base: str,
    landing_is_checkout: bool,
    popup: "Popups",
    payment: Payments | uuid.UUID,
    *,
    flow_slug: str | None = None,
    return_context: str = "direct",
) -> str:
    """Internal thank-you URL for the request's explicit checkout context."""
    if return_context == "portal":
        base = f"{portal_base}/portal/{popup.slug}/thank-you"
    elif landing_is_checkout:
        base = f"{portal_base}/thank-you"
    else:
        base = f"{portal_base}/checkout/{popup.slug}/thank-you"
    payment_id = payment if isinstance(payment, uuid.UUID) else payment.id
    query = [("payment_id", str(payment_id))]
    if flow_slug is not None:
        query.append(("flow", flow_slug))
    return append_query_params(base, query)


def _resolve_application_payment_success_url(
    flow: "SalesFlows",
    application: Applications,
    payment_id: uuid.UUID,
    *,
    items: list[dict],
    amount: Decimal,
    currency: str,
    locale: str | None,
    return_context: str,
) -> str:
    from app.api.shared.enums import LandingMode  # noqa: PLC0415
    from app.api.tenant.utils import get_portal_url  # noqa: PLC0415

    popup = application.popup
    lang = locale or popup.default_language or "en"
    now = datetime.now(UTC)
    human = application.human
    payload = build_thank_you_payload(
        order_id=str(payment_id),
        first_name=human.first_name if human and human.first_name else "",
        email=human.email if human else "",
        items=items,
        amount_total=float(amount),
        currency=currency,
        issued_at=now.isoformat(),
        exp=int(now.timestamp()) + 30 * 60,
    )
    portal_base = get_portal_url(popup.tenant)
    return _resolve_open_checkout_success_url(
        flow,
        _internal_open_checkout_thank_you_url(
            portal_base,
            popup.tenant.landing_mode == LandingMode.checkout,
            popup,
            payment_id,
            flow_slug=flow.slug,
            return_context=return_context,
        ),
        payload,
        locale=lang,
    )


def resolve_patron_template_config(
    session: Session, popup_id: uuid.UUID
) -> dict | None:
    """Return the active patron-preset step's template_config for a popup.

    Returns None only when no enabled patron-preset step exists. A step with a
    NULL or empty template_config is treated as "configured with defaults" and
    returns an empty dict, so callers can validate amounts permissively.

    If somehow multiple steps exist (race before the DB index was enforced),
    picks the one with the lowest order value.
    """
    from app.api.ticketing_step.models import TicketingSteps

    stmt = (
        select(TicketingSteps)
        .where(
            TicketingSteps.popup_id == popup_id,
            TicketingSteps.template == "patron-preset",
            TicketingSteps.is_enabled == True,  # noqa: E712
        )
        .order_by(TicketingSteps.order)
        .limit(1)
    )
    step = session.exec(stmt).first()
    if step is None:
        return None
    return step.template_config or {}


def validate_patron_amount(amount: Decimal, template_config: dict) -> None:
    """Validate a patron donation amount against the step's template_config.

    Raises HTTPException(422) on:
    - amount < template_config["minimum"] when minimum is configured (raw currency units)
    - allow_custom is False and amount not in template_config["presets"]

    Units are raw popup-currency values (e.g. USD 1000 means $1000, not $10).
    A missing `minimum` key means no floor is enforced.
    """
    minimum_raw = template_config.get("minimum")
    if minimum_raw is not None:
        minimum = Decimal(str(minimum_raw))
        if amount < minimum:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"The amount must be at least {minimum}. "
                    "Please enter a valid amount."
                ),
            )

    allow_custom = template_config.get("allow_custom", True)
    if not allow_custom:
        presets = [Decimal(str(p)) for p in template_config.get("presets", [])]
        if amount not in presets:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "The selected amount is not a valid preset option. "
                    "Please choose one of the available amounts."
                ),
            )


def calculate_insurance_amount(
    config: "Any",
    product_quantity_pairs: "list[tuple[Any, int]]",
) -> Decimal:
    """Pure function: compute insurance amount from a flow's fee settings.

    Args:
        config: The flow's `EffectiveFlowConfig` — .insurance_enabled (bool)
            and .insurance_percentage (Decimal|None). Duck-typed on purpose so
            the function stays testable without a database.
        product_quantity_pairs: List of (product, quantity) where product has
            .price (Decimal) and .insurance_eligible (bool).

    Returns:
        Total insurance amount rounded to 2 decimal places.
        Returns Decimal("0") if insurance is disabled or percentage is None.
    """
    if not config.insurance_enabled:
        return Decimal("0")
    if config.insurance_percentage is None:
        return Decimal("0")

    eligible_subtotal = Decimal("0")
    for product, quantity in product_quantity_pairs:
        if product.insurance_eligible:
            eligible_subtotal += product.price * quantity

    return (eligible_subtotal * config.insurance_percentage / 100).quantize(
        MONEY_PRECISION, rounding=ROUND_HALF_UP
    )


def calculate_contribution_amount(
    config: "Any",
    products_subtotal: Decimal,
) -> Decimal:
    """Pure function: compute contribution amount from a flow's fee settings.

    Contribution is MANDATORY when the flow enables it — there is no buyer
    opt-in flag. Mirrors `calculate_insurance_amount` shape but drops the per-product
    eligibility filter (contribution applies over the full pre-fee order subtotal).

    Args:
        config: The flow's `EffectiveFlowConfig` — .contribution_enabled
            (bool) and .contribution_percentage (Decimal|None).
        products_subtotal: Pre-fee snapshot of the order amount
            (post-discount, pre-insurance, pre-contribution).

    Returns:
        Contribution amount rounded to 2 decimal places.
        Returns Decimal("0") if contribution is disabled or percentage is None.
    """
    if not config.contribution_enabled:
        return Decimal("0")
    if config.contribution_percentage is None:
        return Decimal("0")

    return (products_subtotal * config.contribution_percentage / 100).quantize(
        MONEY_PRECISION, rounding=ROUND_HALF_UP
    )


@dataclass
class OpenTicketingAmountLine:
    product_id: uuid.UUID
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    discountable: bool


@dataclass
class OpenTicketingAmounts:
    lines: list[OpenTicketingAmountLine]
    discountable_amount: Decimal
    non_discountable_amount: Decimal
    coupon_id: uuid.UUID | None
    coupon_code: str | None
    discount_value: Decimal | None
    discount_amount: Decimal
    post_discount_amount: Decimal
    insurance_amount: Decimal
    contribution_amount: Decimal
    total_amount: Decimal
    currency: str


def compute_open_ticketing_amounts(
    session: Session,
    popup: Any,
    flow: Any,
    products_map: "dict[uuid.UUID, Products]",
    lines: Any,
    coupon_code: str | None,
    insurance: bool,
    line_prices: "dict[int, Decimal] | None" = None,
) -> OpenTicketingAmounts:
    """Authoritative open-ticketing money math, shared by /purchase and /preview.

    Mirrors the inline computation in ``create_open_ticketing_payment``:
    discountable/non-discountable split, single-coupon discount on the
    discountable bucket, then insurance + contribution fees on the post-discount
    subtotal (fees never compound). No side effects — computes only.

    ``flow`` is the door being bought through, and it decides all three: whether
    a coupon is taken at all, and both fee rates. Sharing this function is what
    keeps the displayed total equal to the charged one, so it has to be the same
    door on both sides — a popup-level answer here would quietly diverge for
    every flow that is not the default.
    """
    amount_lines: list[OpenTicketingAmountLine] = []
    discountable_amount = Decimal("0")
    non_discountable_amount = Decimal("0")

    for index, line in enumerate(lines):
        product = products_map[line.product_id]
        # An accommodation's price is not on the product: it depends on the
        # dates, so the caller resolves it first and passes it in by position
        # (two lines can book the same room type for different dates).
        unit_price = (line_prices or {}).get(index, product.price)
        line_total = unit_price * line.quantity
        is_discountable = not (
            product.category == "patreon" or not product.discountable
        )
        if is_discountable:
            discountable_amount += line_total
        else:
            non_discountable_amount += line_total
        amount_lines.append(
            OpenTicketingAmountLine(
                product_id=product.id,
                quantity=line.quantity,
                unit_price=unit_price,
                line_total=line_total,
                discountable=is_discountable,
            )
        )

    discountable_amount = discountable_amount.quantize(
        MONEY_PRECISION, rounding=ROUND_HALF_UP
    )
    non_discountable_amount = non_discountable_amount.quantize(
        MONEY_PRECISION, rounding=ROUND_HALF_UP
    )
    pre_discount_discountable = discountable_amount

    coupon_id: uuid.UUID | None = None
    resolved_coupon_code: str | None = None
    discount_value: Decimal | None = None
    if coupon_code and discountable_amount > Decimal("0"):
        if flow is None:
            # Every popup is provisioned with a default flow, so reaching here
            # means that invariant is already broken. Say so rather than fail
            # on an attribute.
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="This event is not ready to take coupons yet.",
            )
        coupon = coupons_crud.validate_coupon(
            session, code=coupon_code, popup_id=popup.id, flow_id=flow.id
        )
        discount_value = Decimal(str(coupon.discount_value))
        discountable_amount = _get_discounted_price(discountable_amount, discount_value)
        coupon_id = coupon.id
        resolved_coupon_code = coupon.code

    discount_amount = pre_discount_discountable - discountable_amount
    post_discount_amount = discountable_amount + non_discountable_amount

    from app.api.sales_flow.resolver import build_effective_config  # noqa: PLC0415

    fees = build_effective_config(flow) if flow is not None else None

    insurance_amount = Decimal("0")
    if insurance and post_discount_amount > Decimal("0") and fees:
        insurance_amount = calculate_insurance_amount(
            fees,
            [(products_map[line.product_id], line.quantity) for line in lines],
        )

    contribution_amount = Decimal("0")
    if fees and fees.contribution_enabled and fees.contribution_percentage:
        contribution_amount = calculate_contribution_amount(fees, post_discount_amount)

    total_amount = post_discount_amount + insurance_amount + contribution_amount

    return OpenTicketingAmounts(
        lines=amount_lines,
        discountable_amount=discountable_amount,
        non_discountable_amount=non_discountable_amount,
        coupon_id=coupon_id,
        coupon_code=resolved_coupon_code,
        discount_value=discount_value,
        discount_amount=discount_amount,
        post_discount_amount=post_discount_amount,
        insurance_amount=insurance_amount,
        contribution_amount=contribution_amount,
        total_amount=total_amount,
        currency=popup.currency,
    )


def _require_application_id(application_id: uuid.UUID | None) -> uuid.UUID:
    """Narrow optional application ids for application-based flows."""
    if application_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Application id is required",
        )
    return application_id


def _get_discounted_price(price: Decimal, discount_value: Decimal) -> Decimal:
    """Apply discount percentage to a price."""
    return (price * (1 - discount_value / 100)).quantize(
        MONEY_PRECISION, rounding=ROUND_HALF_UP
    )


def _account_credit(application: Applications) -> Decimal:
    """Return the application's stored credit balance (always-on, no gate).

    This is the ONLY source of truth for the persisted credit balance.
    It does NOT consult edit_passes_enabled — the balance is always spent when
    non-zero (R-BE-03). Callers guard the debit path with `if credit > 0`.
    """
    return Decimal(str(application.credit)) if application.credit else Decimal("0")


def _edit_giveup_credit(application: Applications, discount_value: Decimal) -> Decimal:
    """Calculate the give-up value of previously purchased week/day passes.

    Called ONLY when edit_passes=True. Each AttendeeProducts row represents
    one ticket (quantity=1). Patron rows are donations — they contribute nothing
    to credit. Month/full passes never convert to give-up credit (you cannot
    upgrade out of a longer duration). Mirrors the portal-side filter in
    useCreditCalculation.

    This is LIVE edit math, not a stored balance. It must NEVER be added to
    _account_credit for a non-edit purchase (that would double-count). The
    surplus (give-up > new cart) converts to persistent balance once at
    settlement in the zero/negative branch via adjust_application_credit.
    """
    total = Decimal("0")
    for attendee in application.attendees:
        for ap in attendee.attendee_products:
            if ap.revoked_at is not None:
                continue
            if ap.product.category == "patreon":
                continue
            if ap.product.duration_type not in ("week", "day"):
                continue
            total += ap.product.price

    return _get_discounted_price(total, discount_value)


def _calculate_amounts(
    session: Session,
    requested_products: list[PaymentProductRequest],
    line_prices: "dict[int, Decimal] | None" = None,
) -> tuple[Decimal, Decimal]:
    """
    Calculate standard and non-discountable amounts.

    Buckets:
      - standard: regular discountable products (coupons / group / scholarship
        discounts reduce this side only)
      - non_discountable: products with `discountable=False`, including patreon
        donations (forced via the schema validator). Charged in full, immune to
        any discount.

    Patreon products are a sub-case of non-discountable: their stored `price`
    is 0 and the buyer-chosen donation lives on `unit_price_override`.

    Returns: (standard_amount, non_discountable_amount)
    """
    product_ids = list({rp.product_id for rp in requested_products})
    statement = select(Products).where(
        Products.id.in_(product_ids),  # type: ignore[attr-defined]
        Products.deleted_at.is_(None),  # type: ignore[attr-defined]
    )
    product_models = {p.id: p for p in session.exec(statement).all()}

    attendees: dict[uuid.UUID, dict[str, Decimal]] = {}
    for index, req_prod in enumerate(requested_products):
        product_model = product_models.get(req_prod.product_id)
        if not product_model:
            logger.error(f"Product model not found for ID: {req_prod.product_id}")
            continue

        quantity = req_prod.quantity
        # Accommodations price by date, not by product: the caller resolves
        # the nightly total up front and passes it in keyed by line position.
        unit_price = (line_prices or {}).get(index, product_model.price)
        attendee_id = req_prod.attendee_id
        if attendee_id not in attendees:
            attendees[attendee_id] = {
                "standard": Decimal("0"),
                "non_discountable": Decimal("0"),
            }

        if not product_model.discountable:
            # Patreon donations carry their amount on unit_price_override
            # (product.price is always 0 for patreon). All other
            # non-discountable products use the regular price * quantity.
            if product_model.category == "patreon":
                line_amount = req_prod.unit_price_override or Decimal("0")
            else:
                line_amount = unit_price * quantity
            attendees[attendee_id]["non_discountable"] += line_amount
        else:
            attendees[attendee_id]["standard"] += unit_price * quantity

    standard_amount = sum((a["standard"] for a in attendees.values()), Decimal("0"))
    non_discountable_amount = sum(
        (a["non_discountable"] for a in attendees.values()), Decimal("0")
    )

    logger.info(
        "Amounts calculated - Standard: {}, NonDiscountable: {}",
        standard_amount,
        non_discountable_amount,
    )

    return standard_amount, non_discountable_amount


def _calculate_price(
    standard_amount: Decimal,
    non_discountable_amount: Decimal,
    discount_value: Decimal,
    application: Applications,
    edit_passes: bool,
) -> tuple[Decimal, Decimal]:
    """Calculate final price with discounts and credits.

    Returns (final_price, credit_applied) where credit_applied is the amount
    consumed from application.credit (the stored balance) for this purchase.

    Credit logic (R-BE-02, R-BE-03):
    - The stored balance (_account_credit) is ALWAYS applied, regardless of
      edit_passes_enabled. Gate removed per spec.
    - The edit give-up (_edit_giveup_credit) is added ONLY when edit_passes=True.
      This is live math, not a stored balance — no double-count.
    """
    # Always-on: apply stored balance.
    credit = _account_credit(application)
    # Edit-only: add give-up value of previously purchased passes.
    if edit_passes:
        credit += _edit_giveup_credit(application, discount_value)

    logger.info("Credit applied: {}", credit)

    discounted_standard = standard_amount
    if standard_amount > 0:
        discounted_standard = _get_discounted_price(standard_amount, discount_value)

    # credit_applied is the full stored balance whenever the positive-amount
    # path is reached. In that path, final = discounted_standard - credit +
    # non_discountable_amount > 0, which means credit < discounted_standard +
    # non_discountable_amount, i.e. the entire stored balance is consumed.
    # Capping at discounted_standard only (the old behaviour) under-reported
    # the consumed amount when non_discountable_amount > 0.
    # The zero/negative branch in create_payment overrides preview.credit_applied
    # itself, so this value is only used on the positive-amount (SimpleFi) path.
    credit_applied = _account_credit(application)  # >= 0 by construction

    discounted_standard = discounted_standard - credit

    return discounted_standard + non_discountable_amount, credit_applied


def _simplefi_pricing_overrides(config) -> dict[str, dict[str, float]]:
    """EdgeOS owns pricing: send zero for unset fields, never merchant defaults."""
    result = {}
    for group, names in (
        ("pricing", ("card", "crypto")),
        ("payment_mode_pricing", ("pay_in_full", "installments")),
    ):
        values = {}
        for name in names:
            value = getattr(config, f"simplefi_{name}_adjustment_pct", None)
            values[name] = float(value) if value is not None else 0.0
        result[group] = values
    return result


def _installment_interval(config: "Any | None") -> str:
    """The billing cadence a flow bills its installments on.

    The popup's column is NOT NULL with a `month` default; the flow's is
    nullable like every other Class B column, so a flow that never named an
    interval falls back to the same default rather than handing SimpleFi a
    None it would have to guess at.
    """
    from app.api.shared.enums import InstallmentInterval  # noqa: PLC0415

    interval = getattr(config, "installments_interval", None) if config else None
    return interval or InstallmentInterval.month.value


def _installment_interval_count(config: "Any | None") -> int:
    """How many intervals apart the installments fall. See `_installment_interval`
    for why a missing value becomes the popup column's own default of 1."""
    count = getattr(config, "installments_interval_count", None) if config else None
    return count or 1


def _calculate_max_installments(
    deadline: datetime,
    ceiling: int,
    interval: str,
    interval_count: int,
    now: datetime | None = None,
) -> int:
    """Return how many installment cycles fit before ``deadline``.

    Iterates cycle-by-cycle using ``dateutil.relativedelta`` so month/year
    calendar boundaries are computed identically to SimpleFi (cycle N of a
    plan created on the 31st falls on the last day of the target month, etc).
    A naive ``delta.days // 30`` would silently mismatch SimpleFi's schedule.

    Cycle 1 is "today" (plan creation); subsequent cycles are spaced by
    ``interval * interval_count``. Cycles past ``deadline`` are dropped.
    The result is clamped to ``[1, ceiling]``.
    """
    from calendar import monthrange

    from dateutil.relativedelta import relativedelta

    now = now or datetime.now(UTC)
    if deadline <= now or ceiling < 2:
        return 1

    interval_kwarg = {
        "day": "days",
        "week": "weeks",
        "month": "months",
        "year": "years",
    }[interval]

    count = 1  # cycle 1 is plan creation — always fits
    while count < ceiling:
        offset = relativedelta(**{interval_kwarg: count * interval_count})
        candidate = now + offset
        if interval in ("month", "year"):
            # Mirror SimpleFi's billing_day clipping (Feb 30 -> Feb 28/29).
            _, last_day = monthrange(candidate.year, candidate.month)
            candidate = candidate.replace(day=min(now.day, last_day))
        if candidate > deadline:
            break
        count += 1
    return count


class PaymentsCRUD(BaseCRUD[Payments, PaymentCreate, PaymentUpdate]):
    """CRUD operations for Payments."""

    SORT_FIELDS = {"amount", "status", "created_at"}

    def __init__(self) -> None:
        super().__init__(Payments)

    def get_by_external_id(self, session: Session, external_id: str) -> Payments | None:
        """Get a payment by external ID."""

        statement = select(Payments).where(Payments.external_id == external_id)
        return session.exec(statement).first()

    def get_many(self, session: Session, ids: list[uuid.UUID]) -> list[Payments]:
        """Get payments by id in a single query. Missing ids are skipped."""

        if not ids:
            return []
        statement = select(Payments).where(Payments.id.in_(ids))  # type: ignore[attr-defined]
        return list(session.exec(statement).all())

    def _get_in_progress_installment_plan(
        self,
        session: Session,
        application_id: uuid.UUID,
    ) -> Payments | None:
        """Return the application's in-progress installment plan, or None.

        "In-progress" covers two states:
          - PENDING: SimpleFi plan exists, no installment paid yet.
          - APPROVED with installments_paid < installments_total (or total NULL,
            meaning the activated webhook hasn't filled it yet).

        Completed (paid==total), cancelled, rejected, and expired plans are
        treated as finalized and do NOT block subsequent payments.
        """

        statement = select(Payments).where(
            Payments.application_id == application_id,
            Payments.is_installment_plan == True,  # noqa: E712
            Payments.status.in_(  # type: ignore[attr-defined]
                [PaymentStatus.PENDING.value, PaymentStatus.APPROVED.value]
            ),
            or_(
                Payments.installments_total.is_(None),  # type: ignore[attr-defined]
                Payments.installments_paid < Payments.installments_total,  # type: ignore[operator]
            ),
        )
        return session.exec(statement).first()

    def _validate_open_ticketing_form_data(
        self,
        form_sections: list["FormSections"],
        form_data: dict[str, Any],
    ) -> None:
        """Validate required custom buyer fields. form_data is keyed by raw field name; base fields (email/first_name/last_name) live top-level on BuyerInfo and are validated by Pydantic."""

        # Hidden sections are never rendered in the checkout, so their fields
        # can't be required here.
        required_field_names = {
            field.name
            for section in form_sections
            for field in section.form_fields
            if section.kind == "standard" and not section.hidden and field.required
        }

        missing = [
            field_name
            for field_name in required_field_names
            if form_data.get(field_name) in (None, "", [])
        ]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Missing required form fields",
            )

        popup_field_names = {
            field.name
            for section in form_sections
            for field in section.form_fields
            if section.kind == "standard"
        }
        invalid_names = [
            field_name
            for field_name in form_data
            if field_name not in popup_field_names
        ]
        if invalid_names:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Form data contains unknown fields",
            )

    def _build_buyer_snapshot(
        self,
        form_sections: list["FormSections"],
        form_fields: list["FormFields"],
        form_data: dict[str, Any],
        attribution: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Capture purchase-time labels and answer values for checkout payments.

        ``attribution`` carries the marketing params captured from the checkout
        entry URL (utm_*, fbclid, landing_segment, anonymous_id). Stored under a
        namespaced key so an outbound purchase webhook can read it back later.
        """

        sections_snapshot: list[dict[str, Any]] = []

        ordered_sections = sorted(
            [section for section in form_sections if section.kind == "standard"],
            key=lambda section: section.order,
        )

        for section in ordered_sections:
            ordered_fields = sorted(
                section.form_fields, key=lambda field: field.position
            )
            fields_snapshot = []
            for field in ordered_fields:
                fields_snapshot.append(
                    {
                        "field_id": str(field.id),
                        "field_name": field.name,
                        "field_label": field.label,
                        "field_type": field.field_type,
                        "value": form_data.get(field.name),
                    }
                )

            sections_snapshot.append(
                {
                    "section_id": str(section.id),
                    "section_label": section.label,
                    "section_order": section.order,
                    "fields": fields_snapshot,
                }
            )

        unsectioned = sorted(
            [field for field in form_fields if field.section_id is None],
            key=lambda field: field.position,
        )
        if unsectioned:
            sections_snapshot.append(
                {
                    "section_id": None,
                    "section_label": "Form details",
                    "section_order": len(sections_snapshot),
                    "fields": [
                        {
                            "field_id": str(f.id),
                            "field_name": f.name,
                            "field_label": f.label,
                            "field_type": f.field_type,
                            "value": form_data.get(f.name),
                        }
                        for f in unsectioned
                    ],
                }
            )

        snapshot: dict[str, Any] = {
            "schema_version": 1,
            "submitted_at": datetime.now(UTC).isoformat(),
            "sections": sections_snapshot,
        }
        if attribution:
            snapshot["attribution"] = attribution
        return snapshot

    def _finalize_zero_amount_payment(
        self,
        session: Session,
        payment: Payments,
        products: list[PaymentProductRequest],
        *,
        replace_access: bool = False,
    ) -> Payments:
        """Auto-approve a $0 payment and materialize tickets, flush-only.

        Used by checkout flows that converge on the same write:
        - authenticated application checkout when discounts zero the cart
        - anonymous open-ticketing checkout when a 100% coupon zeroes it

        Sets status=APPROVED and materializes product units for the payment.
        Does NOT commit; callers own the transaction and email dispatch.
        """

        payment.status = PaymentStatus.APPROVED.value
        session.flush()
        self._reconcile_payment_fulfillment(
            session, payment, replace_access=replace_access
        )
        return payment

    def preview_open_ticketing(
        self,
        session: Session,
        obj: "CheckoutPreviewRequest",
        popup: "Popups",
        flow: "Any",
        current_human: "HumanPublic | None" = None,
    ) -> "CheckoutPreviewResponse":
        """Evaluate the shared checkout gate and return its quote."""
        from app.api.checkout.gate_quote import evaluate_gate_quote

        return evaluate_gate_quote(
            session,
            popup,
            flow,
            obj.products,
            coupon_code=obj.coupon_code,
            insurance=obj.insurance,
            buyer=obj.buyer,
            current_human=current_human,
        ).response

    @staticmethod
    def _assign_unassigned_tickets_to_buyer(
        obj: "OpenTicketingPurchaseCreate",
        products: list[Products],
        buyer_human_id: uuid.UUID,
    ) -> "OpenTicketingPurchaseCreate":
        """Open checkout assigns unspecified ticket holders to the buyer.

        Quantity represents ticket units, not new people. Explicit recipients
        retain their identity; all other ticket lines share one buyer snapshot.
        """
        ticket_ids = {
            product.id
            for product in products
            if (product.category or "").lower() == "ticket"
        }
        obj = obj.model_copy(deep=True)
        unassigned = [
            line
            for line in obj.products
            if line.product_id in ticket_ids
            and line.attendee_id is None
            and line.recipient_key is None
        ]
        if not unassigned:
            return obj

        buyer_recipient = next(
            (r for r in obj.recipients if r.human_id == buyer_human_id), None
        )
        if buyer_recipient is None:
            keys = {r.recipient_key for r in obj.recipients}
            key = str(uuid.uuid4())
            while key in keys:
                key = str(uuid.uuid4())
            buyer_recipient = PaymentRecipientRequest(
                recipient_key=key,
                human_id=buyer_human_id,
                name=f"{obj.buyer.first_name} {obj.buyer.last_name}".strip()
                or obj.buyer.email,
                email=obj.buyer.email,
                profile_snapshot=obj.buyer.form_data.copy(),
            )
            obj.recipients.append(buyer_recipient)
        for line in unassigned:
            line.recipient_key = buyer_recipient.recipient_key
        return obj

    def create_open_ticketing_payment(
        self,
        session: Session,
        obj: "OpenTicketingPurchaseCreate",
        popup: "Popups",
        tenant: "Tenants",
        flow_slug: str,
        attribution: dict[str, str | None] | None = None,
        current_human: "HumanPublic | None" = None,
    ) -> tuple[Payments, str, str | None]:
        """Create an open-ticketing payment, defaulting ticket holders to the buyer.

        Returns ``(payment, checkout_url, redirect_url)``. ``checkout_url`` is the
        SimpleFi-hosted payment page (empty for a zero-amount bypass).
        ``redirect_url`` is set only for the zero-amount bypass when the popup
        configures a custom open-checkout success URL — paid flows redirect via
        SimpleFi and return None.

        The canonical flow slug resolves through the full `resolve_flow`
        contract (unknown, unavailable, inactive, or wrong-type -> 404/403).
        `assert_upsale_eligible` is a no-op unless the resolved flow is
        upsale-type.
        """
        from app.api.checkout.gate_quote import (
            assert_quote_current,
            evaluate_gate_quote,
            resolve_checkout_flow,
        )
        from app.api.popup.status import is_popup_open
        from app.api.sales_flow.resolver import build_effective_config
        from app.api.sales_flow.schemas import SalesFlowType
        from app.api.tenant.utils import get_portal_url
        from app.services.simplefi import get_simplefi_client

        # Active and not past its last day.
        if not is_popup_open(popup):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Popup is not active",
            )
        # The flow decides. It is required at every anonymous checkout entry
        # point, so no popup-level fallback can price or charge another flow.
        target_flow = resolve_checkout_flow(
            session,
            popup,
            flow_slug,
            require_types={SalesFlowType.direct, SalesFlowType.upsale},
        )
        gate = evaluate_gate_quote(
            session,
            popup,
            target_flow,
            obj.products,
            coupon_code=obj.coupon_code,
            insurance=obj.insurance,
            buyer=obj.buyer,
            current_human=current_human,
            lock_products=True,
            require_complete=True,
        )
        if obj.quote_token:
            assert_quote_current(obj.quote_token, gate)

        from app.api.form_field.models import FormFields
        from app.api.form_section.models import FormSections

        flow_sections_statement = (
            select(FormSections)
            .where(FormSections.sales_flow_id == target_flow.id)
            .options(selectinload(FormSections.form_fields))  # ty: ignore[invalid-argument-type]
            .order_by(FormSections.order)  # type: ignore[arg-type]
        )
        flow_form_sections = list(session.exec(flow_sections_statement).all())
        flow_form_fields = list(
            session.exec(
                select(FormFields).where(FormFields.sales_flow_id == target_flow.id)
            ).all()
        )
        buyer = humans_crud.find_or_create(
            session,
            email=obj.buyer.email,
            tenant_id=tenant.id,
            default_first_name=obj.buyer.first_name,
            default_last_name=obj.buyer.last_name,
        )
        # `find_or_create`'s `default_*` args only apply when it INSERTS — it
        # never touches an existing row. An email already in `humans` (an
        # earlier purchase, an admin import, or simply a past login) is the
        # common case here, so everything the buyer typed was being dropped;
        # only `email` survived, because it is the lookup key rather than
        # something the form ever wrote.
        #
        # Backfill blanks only — never overwrite. A populated field was set by
        # someone who knows better than a checkout form (an admin, an import),
        # and `test_create_open_ticketing_payment_does_not_overwrite_existing_human`
        # pins that: a returning buyer's typed name must not clobber the human's
        # curated one. That purchase-time name still reaches the Attendee row,
        # which is where a per-purchase name belongs.
        if not buyer.first_name and obj.buyer.first_name:
            buyer.first_name = obj.buyer.first_name
        if not buyer.last_name and obj.buyer.last_name:
            buyer.last_name = obj.buyer.last_name
        session.add(buyer)

        valid_products = gate.products
        products_map = {product.id: product for product in valid_products}
        obj = self._assign_unassigned_tickets_to_buyer(obj, valid_products, buyer.id)
        selected_recipients = self._validate_recipient_requests(
            session,
            obj.recipients,
            obj.products,
            valid_products,
            buyer_human_id=buyer.id,
            tenant_id=tenant.id,
            popup_id=popup.id,
            sales_flow_id=target_flow.id,
        )
        self._validate_open_attendee_lines(
            session,
            obj.products,
            valid_products,
            buyer_human_id=buyer.id,
            tenant_id=tenant.id,
            popup_id=popup.id,
            sales_flow_id=target_flow.id,
        )
        resolved_stays = gate.accommodation_lines
        stay_prices = accommodation_payments.line_prices(resolved_stays)
        # ADR-2 supersede pre-step + advisory lock: the ENTIRE new machinery
        # (proof gate, supersede, advisory lock, sibling re-check) is gated on
        # SUPERSEDE_PENDING_ENABLED so that setting it to False restores exact
        # pre-PR behavior — sequential same-buyer purchases succeed without any
        # hold on the lock or 409 from the sibling re-check.
        from app.core.config import settings as _settings

        # Filter inside the snapshot builder: replacing popup.form_sections
        # would cascade-delete sections belonging to other flows.
        buyer_snapshot = self._build_buyer_snapshot(
            flow_form_sections,
            flow_form_fields,
            obj.buyer.form_data,
            attribution=(
                obj.attribution.model_dump(exclude_none=True)
                if obj.attribution
                else None
            ),
        )
        buyer_name = (
            f"{obj.buyer.first_name} {obj.buyer.last_name}".strip() or obj.buyer.email
        )

        # _got_oc_lock tracks whether the advisory lock was acquired.
        # The post-lock sibling re-check is gated on _got_oc_lock so it only
        # runs inside the valid-proof path (where the lock is held).
        # With transaction-level locks the finally block needs no explicit
        # unlock, but _got_oc_lock is kept for the guard logic.
        _got_oc_lock = False

        if _settings.SUPERSEDE_PENDING_ENABLED:
            # Security gate (Change 1 / security review): supersede of a prior
            # PENDING payment may ONLY run when the request carries a valid cart
            # continuity proof (signed cart id from the abandoned-cart restore
            # flow).  Without proof, an anonymous attacker could cancel any
            # buyer's pending payment by guessing their email.
            #
            # Valid proof: cid+sig HMAC valid for this popup's signing secret
            # AND the referenced cart belongs to this email+popup.
            # Missing/invalid proof + pending payment present → 409
            #   pending_payment_exists (NO SimpleFi call made).
            # Missing/invalid proof + no pending payment → proceed normally.
            _has_proof = self._validate_cart_continuity_proof(
                session,
                popup,
                obj.buyer.email,
                obj.cid,
                obj.sig,
                sales_flow_id=target_flow.id,
            )

            if _has_proof:
                # Valid continuity proof: cancel any prior PENDING payment
                # BEFORE acquiring the advisory lock and BEFORE reservation.
                # SimpleFi cancel MUST NOT be called while holding any DB lock.
                # supersede commits the hold release so the reservation sees freed holds.
                self.supersede_pending_payments(
                    session,
                    email=obj.buyer.email,
                    popup_id=popup.id,
                    locale=obj.locale,
                    return_context=obj.return_context,
                )

                # ADR-2 advisory lock: serialize concurrent open-checkout
                # requests for the same email+popup_id.  Prevents duplicate
                # SimpleFi cancel calls (robustness) and is the serialization
                # point for the sibling re-check inside the try block.
                #
                # TRANSACTION-LEVEL lock (pg_try_advisory_xact_lock): released
                # automatically when the surrounding transaction commits or rolls
                # back.  This avoids the connection-pooling hazard of
                # session-level locks where session.commit() can return the
                # connection to the pool before the explicit pg_advisory_unlock
                # in the finally block, leaving the lock held indefinitely.
                # Non-blocking: abort with 409 if another request holds the lock.
                _oc_lock_key = f"{popup.id}:{obj.buyer.email.lower()}"
                _got_oc_lock = session.execute(
                    text("SELECT pg_try_advisory_xact_lock(hashtext(:key)::bigint)"),
                    {"key": _oc_lock_key},
                ).scalar()
                if not _got_oc_lock:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "code": "concurrent_payment_in_progress",
                            "message": (
                                "Another checkout is currently in progress for this email. "
                                "Please wait a moment and try again."
                            ),
                        },
                    )
            else:
                # No valid proof: guard against anonymous requests that would
                # otherwise supersede a legitimate buyer's pending payment.
                # Critical invariant: NO SimpleFi call is made here.
                if (
                    self._find_pending_by_email_popup(
                        session, obj.buyer.email, popup.id
                    )
                    is not None
                ):
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail={
                            "code": "pending_payment_exists",
                            "message": (
                                "A payment is already in progress for this email. "
                                "Please complete your existing checkout or wait for it to expire."
                            ),
                        },
                    )
                # No pending payment → proceed to create the new payment normally.

        try:
            if _settings.SUPERSEDE_PENDING_ENABLED and _got_oc_lock:
                # ADR-2 post-lock sibling re-check (under advisory lock, NO
                # SimpleFi call): abort if a concurrent request already created
                # a new PENDING payment for the same email+popup_id between the
                # supersede step and this lock acquisition.  Only runs on the
                # valid-proof path (where _got_oc_lock is True) — skipped when
                # the no-proof path is taken or SUPERSEDE_PENDING_ENABLED=False.
                self._check_no_pending_sibling_by_email_popup(
                    session, obj.buyer.email, popup.id
                )

            # Atomically decrement total-stock counters (409 if sold out).
            self._decrement_total_stocks(session, obj.products, valid_products)

            # Store buyer email (lowercase) in snapshot for supersede JSONB lookup
            # on future payment attempts by the same buyer.
            buyer_snapshot["buyer_email"] = obj.buyer.email.lower()
            buyer_snapshot["buyer_name"] = buyer_name

            payment = Payments(
                tenant_id=tenant.id,
                application_id=None,
                popup_id=popup.id,
                buyer_human_id=buyer.id,
                # Provenance only (design D7) — the flow this payment was
                # made through, never read back for authorization/pricing.
                sales_flow_id=target_flow.id if target_flow is not None else None,
                status=PaymentStatus.PENDING.value,
                amount=Decimal("0"),
                currency=popup.currency,
                source=PaymentSource.SIMPLEFI.value,
                buyer_snapshot=buyer_snapshot,
                meta_fbc=(attribution or {}).get("fbc"),
                meta_fbp=(attribution or {}).get("fbp"),
                meta_client_ip=(attribution or {}).get("client_ip"),
                meta_client_user_agent=(attribution or {}).get("client_user_agent"),
                ga_client_id=(attribution or {}).get("ga_client_id"),
                ga_session_id=(attribution or {}).get("ga_session_id"),
            )
            session.add(payment)
            session.flush()
            recipient_snapshots = self._snapshot_recipients(
                session, payment, selected_recipients
            )

            # Snapshot rows for the order (one PaymentProducts per unit).
            # AttendeeProducts are created by approve_payment via
            # _add_products_to_attendees when the webhook confirms the payment.
            # Pre-creating them here caused duplicates (double the tickets) on
            # every approved checkout.
            # Reserve the rooms first, so the booking id is already in each
            # line's metadata when the snapshot rows below copy it. Same
            # transaction as the payment: a failure anywhere releases them.
            stay_bookings = accommodation_payments.create_holds(
                session,
                payment_id=payment.id,
                resolved=resolved_stays,
                lines=obj.products,
                hold_expires_at=datetime.now(UTC)
                + timedelta(minutes=_settings.PENDING_SWEEP_STALE_MINUTES),
                human_id=buyer.id,
                buyer_name=buyer_name,
                buyer_email=obj.buyer.email,
            )

            payment_products: list[PaymentProducts] = []
            for line_index, line in enumerate(obj.products):
                product = products_map[line.product_id]
                # For a stay this is the quote total, not the product's price:
                # the product row only carries the base nightly rate.
                stay_price = stay_prices.get(line_index)
                for _ in range(line.quantity):
                    pp = PaymentProducts(
                        tenant_id=tenant.id,
                        payment_id=payment.id,
                        product_id=product.id,
                        attendee_id=line.attendee_id,
                        payment_recipient_id=(
                            recipient_snapshots[line.recipient_key].id
                            if line.recipient_key
                            else None
                        ),
                        quantity=1,
                        product_name=product.name,
                        product_description=product.description,
                        product_price=product.price,
                        product_category=product.category or "",
                        requires_check_in_snapshot=product.requires_check_in,
                        product_currency=popup.currency,
                        effective_unit_price=stay_price,
                        purchase_metadata=line.purchase_metadata,
                    )
                    session.add(pp)
                    payment_products.append(pp)

            if stay_bookings:
                session.flush()
                accommodation_payments.attach_payment_products(
                    session, payment_id=payment.id, bookings=stay_bookings
                )

            # Authoritative amounts — the SAME math POST /checkout/{slug}/preview
            # serves, so the displayed total always matches what is charged.
            # Coupon consumption stays deferred below (this computes only).
            amounts = gate.amounts
            if amounts.coupon_id is not None:
                payment.coupon_id = amounts.coupon_id
                payment.coupon_code = amounts.coupon_code
                payment.discount_value = amounts.discount_value

            # Dev's shared math already applied the coupon and both fees, and
            # sharing it with /preview is what keeps the displayed total equal
            # to the charged one. The flow it was handed decided all three.
            post_discount_amount = amounts.post_discount_amount
            payment.amount = post_discount_amount

            # Preserve the ORIGINAL conditional field assignment EXACTLY so the
            # persisted payment row is byte-identical to the pre-refactor code
            # (no None -> 0.00 drift on insurance_amount / contribution_amount).
            if obj.insurance and post_discount_amount > Decimal("0"):
                payment.insurance_amount = amounts.insurance_amount
                payment.amount += amounts.insurance_amount

            flow_fees = build_effective_config(target_flow, popup)
            if (
                flow_fees
                and flow_fees.contribution_enabled
                and flow_fees.contribution_percentage
            ):
                payment.contribution_amount = amounts.contribution_amount
                payment.amount += amounts.contribution_amount

            # Resolve the open-checkout success redirect once, reused by the
            # zero-amount bypass (returned as redirect_url) and the paid path
            # (handed to SimpleFi as the success URL). Snapshot the order now so
            # both the external (signed) and portal (unsigned) thank-you pages
            # can render it. URL construction is landing-mode aware: when
            # landing_mode=checkout the custom domain IS the checkout (no slug).
            from app.api.shared.enums import LandingMode  # noqa: PLC0415

            portal_base = get_portal_url(tenant)
            landing_is_checkout = tenant.landing_mode == LandingMode.checkout
            now = datetime.now(UTC)
            thank_you_payload = _build_purchase_thank_you_payload(
                popup,
                payment,
                obj,
                products_map,
                issued_at=now.isoformat(),
                exp=int(now.timestamp()) + 30 * 60,
            )
            success_redirect = _resolve_open_checkout_success_url(
                target_flow,
                _internal_open_checkout_thank_you_url(
                    portal_base,
                    landing_is_checkout,
                    popup,
                    payment,
                    flow_slug=target_flow.slug,
                    return_context=obj.return_context,
                ),
                thank_you_payload,
                locale=obj.locale or popup.default_language or "en",
            )

            # Zero-amount short-circuit: a 100% coupon zeroed the cart, so
            # SimpleFI has nothing to charge and would either reject or auto-
            # approve without firing the webhook. Share the auto-approval path
            # with the authenticated flow so both stay in lock-step (without
            # this, the open-ticketing buyer never received tickets nor the
            # confirmation email).
            if payment.amount == Decimal("0"):
                # A 100% coupon zeroed the cart: consume it now, alongside the
                # auto-approval, since this branch never reaches SimpleFi.
                if payment.coupon_id:
                    coupons_crud.use_coupon(session, payment.coupon_id)
                self._finalize_zero_amount_payment(
                    session,
                    payment,
                    [
                        PaymentProductRequest(
                            product_id=pp.product_id,
                            attendee_id=pp.attendee_id,
                            recipient_key=pp.recipient_key,
                            quantity=pp.quantity,
                            purchase_metadata=pp.purchase_metadata,
                        )
                        for pp in payment_products
                    ],
                )
                # Helper is flush-only — own the commit here so the router
                # can fire the confirmation email against the persisted row.
                session.commit()
                session.refresh(payment)
                # No SimpleFi checkout exists for a zero-amount purchase, so we
                # perform the success redirect ourselves: the resolved URL is the
                # custom page (signed when configured) or the portal thank-you
                # carrying the order data. The portal redirects the buyer there.
                return payment, "", success_redirect

            simplefi_api_key = target_flow.simplefi_api_key or popup.simplefi_api_key
            if not simplefi_api_key:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Payment provider not configured for this popup",
                )

            simplefi_client = get_simplefi_client(simplefi_api_key)

            # SimpleFi performs the redirect, so hand it the resolved success URL
            # (custom-signed, or the portal thank-you with the order data). The
            # cancel URL returns to this sales flow unless it overrides it.
            # Application-backed payments use their own redirects below.
            success_url = success_redirect
            cancel_url = _resolve_open_checkout_cancel_url(
                target_flow,
                portal_base,
                popup,
                locale=obj.locale or popup.default_language or "en",
            )
            reference = {
                "email": buyer.email,
                "human_id": str(buyer.id),
                "popup_id": str(popup.id),
                "type": "open_ticketing",
                "payment_id": str(payment.id),
                "products": [
                    {
                        "product_id": str(line.product_id),
                        "name": products_map[line.product_id].name,
                        "quantity": line.quantity,
                    }
                    for line in obj.products
                ],
            }

            # Same installment-plan eligibility as the pass-purchase path —
            # open-ticketing buyers are anonymous but provide an email, which
            # is all SimpleFi needs to create a plan.
            max_installments: int | None = None
            if (
                flow_fees
                and flow_fees.installments_enabled
                and flow_fees.installments_deadline is not None
                and flow_fees.installments_max is not None
            ):
                computed = _calculate_max_installments(
                    flow_fees.installments_deadline,
                    flow_fees.installments_max,
                    _installment_interval(flow_fees),
                    _installment_interval_count(flow_fees),
                )
                if computed >= 2:
                    max_installments = computed

            # W3/S3 invariant: SimpleFi CREATE stays inside the advisory lock.
            # Releasing the lock before create_payment would re-open the
            # duplicate-PENDING window: a second request could pass the sibling
            # re-check (finding no PENDING yet) and race to create a second
            # SimpleFi link for the same buyer.
            # The transaction-level advisory lock (pg_try_advisory_xact_lock) is
            # held for the entire current transaction.  session.commit() below
            # commits the new payment row AND atomically releases the lock — so
            # any subsequent lock holder is guaranteed to find the committed row
            # in the sibling re-check.  No explicit unlock is needed.
            simplefi_response = simplefi_client.create_payment(
                **_simplefi_pricing_overrides(flow_fees),
                amount=payment.amount,
                popup_slug=popup.slug,
                tenant_slug=tenant.slug,
                currency=popup.currency,
                reference=reference,
                memo=f"{popup.name} — open ticketing",
                portal_base_override=portal_base,
                success_path=success_url,
                cancel_path=cancel_url,
                max_installments=max_installments,
                installment_interval=_installment_interval(flow_fees),
                installment_interval_count=_installment_interval_count(flow_fees),
                user_email=buyer.email,
                plan_name=popup.name,
                success_behavior=popup.simplefi_success_behavior,
            )

            payment.external_id = simplefi_response.id
            payment.status = simplefi_response.status
            payment.checkout_url = simplefi_response.checkout_url
            # When the response signals an installment plan, external_id is an
            # installment_plan_id and installments_total stays NULL until the
            # installment_plan_activated webhook delivers the buyer's pick.
            payment.is_installment_plan = simplefi_response.is_installment_plan
            payment.installments_paid = (
                0 if simplefi_response.is_installment_plan else None
            )
            session.add(payment)
            # Consume the coupon only now that SimpleFi accepted the payment, so
            # a provider failure above never burns a single-use code.
            if payment.coupon_id:
                coupons_crud.use_coupon(session, payment.coupon_id)
            session.commit()
            session.refresh(payment)
            if simplefi_response.status == PaymentStatus.APPROVED.value:
                _schedule_committed_webhooks(session, payment)
            # Paid flow: SimpleFi performs the success redirect itself (to the
            # signed success_url built above), so redirect_url is None.
            return payment, simplefi_response.checkout_url, None
        except HTTPException:
            session.rollback()
            raise
        except Exception as exc:
            session.rollback()
            logger.error(f"Failed to create open ticketing payment: {exc}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to create payment with payment provider",
            ) from exc
        finally:
            # Transaction-level advisory lock (pg_try_advisory_xact_lock) is
            # released automatically on commit or rollback — no explicit unlock
            # needed here.  The finally block is kept as documentation that this
            # is intentionally a no-op for the lock: the commit at the end of
            # the try block (or the rollback in the except blocks) handles it.
            pass

    def find_by_human_popup(
        self,
        session: Session,
        human_id: uuid.UUID,
        popup_id: uuid.UUID,
        skip: int = 0,
        limit: int = 50,
    ) -> tuple[list[Payments], int]:
        """Find all payments owned by (human_id, popup_id) via dual-path predicate.

        Ownership is resolved through two legs:
        1. Application leg: payment.application.human_id == human_id
           AND payment.popup_id == popup_id (via popup_id denorm column).
        2. Direct-sale leg: payment has no application, but has a PaymentProducts
           row pointing to an Attendee with human_id == human_id AND popup_id == popup_id.

        A UNION of payment IDs from both legs avoids duplicates. Ordered by
        created_at DESC. Returns (rows, total_count) for paginated response.
        """
        from app.api.attendee.models import Attendees

        # Application leg: payment has an application owned by this human for this popup
        app_leg = (
            select(Payments.id)
            .join(Applications, Payments.application_id == Applications.id)  # type: ignore[arg-type]
            .where(
                Applications.human_id == human_id,
                Applications.popup_id == popup_id,
            )
        )

        # Direct-sale leg: payment itself has no application, but its product
        # snapshot can legitimately reuse an attendee linked to one. Ownership
        # follows that real attendee's Human, not the attendee's origin.
        direct_leg = (
            select(Payments.id)
            .join(PaymentProducts, PaymentProducts.payment_id == Payments.id)  # type: ignore[arg-type]
            .join(Attendees, PaymentProducts.attendee_id == Attendees.id)  # type: ignore[arg-type]
            .where(
                Payments.application_id.is_(None),  # type: ignore[union-attr]
                Attendees.human_id == human_id,
                Attendees.popup_id == popup_id,
            )
        )

        snapshot_leg = select(Payments.id).where(
            Payments.buyer_human_id == human_id,
            Payments.popup_id == popup_id,
        )

        union_ids = app_leg.union(direct_leg, snapshot_leg).subquery()

        count_statement = select(func.count()).where(
            Payments.id.in_(select(union_ids.c.id))  # type: ignore[arg-type]
        )
        total = session.exec(count_statement).one()

        statement = (
            select(Payments)
            .where(Payments.id.in_(select(union_ids.c.id)))  # type: ignore[arg-type]
            .order_by(desc(Payments.created_at))  # type: ignore[arg-type]
            .options(
                selectinload(Payments.products_snapshot).selectinload(  # ty: ignore[invalid-argument-type]
                    PaymentProducts.attendee  # ty: ignore[invalid-argument-type]
                ),
            )
            .offset(skip)
            .limit(limit)
        )
        results = list(session.exec(statement).all())
        return results, total

    def find_by_application(
        self,
        session: Session,
        application_id: uuid.UUID,
        skip: int = 0,
        limit: int = 100,
    ) -> tuple[list[Payments], int]:
        """Find payments by application_id."""

        statement = select(Payments).where(Payments.application_id == application_id)

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        statement = statement.order_by(desc(Payments.created_at))  # type: ignore[arg-type]
        statement = statement.offset(skip).limit(limit)
        results = list(session.exec(statement).all())

        return results, total

    def get_latest_by_application(
        self,
        session: Session,
        application_id: uuid.UUID,
    ) -> Payments | None:
        """Get the most recent payment for an application."""

        statement = (
            select(Payments)
            .where(Payments.application_id == application_id)
            .order_by(desc(Payments.created_at))  # type: ignore[arg-type]
            .limit(1)
        )
        return session.exec(statement).first()

    def get_latest_fee_payment(
        self,
        session: Session,
        application_id: uuid.UUID,
    ) -> Payments | None:
        """Get the most recent application_fee payment for an application."""
        from app.api.payment.schemas import PaymentType

        statement = (
            select(Payments)
            .where(
                Payments.application_id == application_id,
                Payments.payment_type == PaymentType.APPLICATION_FEE.value,
            )
            .order_by(desc(Payments.created_at))  # type: ignore[arg-type]
            .limit(1)
        )
        return session.exec(statement).first()

    def get_portal_owned_payment(
        self,
        session: Session,
        payment_id: uuid.UUID,
        current_human_id: uuid.UUID,
    ) -> Payments | None:
        """Get a payment owned by the current portal human.

        Ownership rules:
        - Application payment: application.human_id matches current human.
        - Direct-sale payment: any snapshot attendee human_id matches current human.
        """

        statement = (
            select(Payments)
            .where(Payments.id == payment_id)
            .options(
                selectinload(Payments.application).selectinload(Applications.human),  # ty: ignore[invalid-argument-type]
                selectinload(Payments.application).selectinload(Applications.popup),  # ty: ignore[invalid-argument-type]
                selectinload(Payments.popup),  # ty: ignore[invalid-argument-type]
                selectinload(Payments.products_snapshot)  # ty: ignore[invalid-argument-type]
                .selectinload(PaymentProducts.attendee)  # ty: ignore[invalid-argument-type]
                .selectinload(Attendees.human),  # ty: ignore[invalid-argument-type]
            )
        )
        payment = session.exec(statement).first()
        if payment is None:
            return None

        if payment.buyer_human_id == current_human_id:
            return payment

        if (
            payment.application is not None
            and payment.application.human_id == current_human_id
        ):
            return payment

        for product_snapshot in payment.products_snapshot:
            attendee = product_snapshot.attendee
            if attendee is not None and attendee.human_id == current_human_id:
                return payment

        return None

    def create_fee_payment(
        self,
        session: Session,
        application: "Applications",
        popup: "Popups",
    ) -> Payments:
        """Create an application fee payment for an application in PENDING_FEE status.

        Validates application status, popup configuration, and absence of an existing
        pending fee payment before creating a new one via SimpleFI.
        """
        from app.api.application.schemas import ApplicationStatus
        from app.api.payment.schemas import PaymentStatus, PaymentType
        from app.api.sales_flow.models import SalesFlows  # noqa: PLC0415
        from app.api.sales_flow.resolver import config_for  # noqa: PLC0415
        from app.api.tenant.utils import get_portal_url

        # 1. Validate application is pending fee
        if application.status != ApplicationStatus.PENDING_FEE.value:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Application is not awaiting fee payment",
            )

        # 2. Validate the flow this application came through charges a fee
        fee_config = config_for(
            session,
            sales_flow_id=application.sales_flow_id,
            popup_id=application.popup_id,
        )
        payment_flow = (
            session.get(SalesFlows, application.sales_flow_id)
            if application.sales_flow_id
            else None
        )
        simplefi_api_key = (
            payment_flow.simplefi_api_key if payment_flow else None
        ) or popup.simplefi_api_key
        application_fee_amount = fee_config.application_fee_amount
        if (
            not fee_config.requires_application_fee
            or application_fee_amount is None
            or application_fee_amount <= 0
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Popup is not configured to require an application fee",
            )

        # 3. Check for existing pending fee payment
        existing = self.get_latest_fee_payment(session, application.id)
        if existing and existing.status == PaymentStatus.PENDING.value:
            if not simplefi_api_key:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Payment provider not configured for this popup",
                )

            from app.services.simplefi import get_simplefi_client

            simplefi_client = get_simplefi_client(simplefi_api_key)

            if not existing.external_id:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Unable to confirm the existing fee payment. Please try again later; do not pay again.",
                )

            if existing.external_id:
                try:
                    remote_payment = simplefi_client.get_payment_request_status(
                        existing.external_id
                    )
                    remote_status = (remote_payment.status or "").lower()

                    if remote_status == PaymentStatus.PENDING.value:
                        raise HTTPException(
                            status_code=status.HTTP_409_CONFLICT,
                            detail=f"A pending fee payment already exists. Checkout URL: {existing.checkout_url}",
                        )

                    if remote_status == PaymentStatus.APPROVED.value:
                        # Paid while the buyer was away: approve it like any
                        # other path instead of charging a second fee.
                        from app.api.payment.fee_approval import apply_fee_approval

                        result = apply_fee_approval(
                            session,
                            existing.id,
                            amount_charged=remote_payment.amount_charged,
                        )
                        raise ApplicationFeeAlreadyPaidError(result)

                    status_map = {
                        "rejected": PaymentStatus.REJECTED.value,
                        "expired": PaymentStatus.EXPIRED.value,
                        "cancelled": PaymentStatus.CANCELLED.value,
                        "canceled": PaymentStatus.CANCELLED.value,
                    }
                    if remote_status not in status_map:
                        raise HTTPException(
                            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="Unable to confirm the existing fee payment. Please try again later; do not pay again.",
                        )
                    existing.status = status_map[remote_status]
                    session.add(existing)
                    session.commit()
                    session.refresh(existing)
                except (HTTPException, ApplicationFeeAlreadyPaidError):
                    raise
                except Exception as exc:
                    logger.warning(
                        "Failed to sync existing fee payment {} with SimpleFI: {}. Preserving the pending fee payment.",
                        existing.id,
                        exc,
                    )
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Unable to confirm the existing fee payment. Please try again later; do not pay again.",
                    ) from exc

        # 4. Snapshot fee amount from popup
        fee_amount = Decimal(str(application_fee_amount))

        # 5. Validate SimpleFI is configured
        if not simplefi_api_key:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Payment provider not configured for this popup",
            )

        from app.services.simplefi import get_simplefi_client

        simplefi_client = get_simplefi_client(simplefi_api_key)

        # Keep both returns scoped to the application that incurred this fee.
        portal_base = get_portal_url(popup.tenant)
        cancel_path = (
            f"{portal_base}/portal/{popup.slug}/application"
            f"?flow={application.sales_flow_id}"
        )
        success_path = (
            f"{portal_base}/portal/{popup.slug}"
            f"?flow={application.sales_flow_id}&checkout=success"
        )

        reference = {
            "email": application.human.email if application.human else "",
            "application_id": str(application.id),
            "type": "application_fee",
        }

        try:
            logger.info(
                "Creating SimpleFI application fee payment: application_id={} popup_id={} tenant_id={} amount={} currency={} success_path={} cancel_path={}",
                application.id,
                popup.id,
                application.tenant_id,
                fee_amount,
                popup.currency,
                success_path,
                cancel_path,
            )
            simplefi_response = simplefi_client.create_payment(
                **_simplefi_pricing_overrides(fee_config),
                amount=fee_amount,
                popup_slug=popup.slug,
                tenant_slug=popup.tenant.slug,
                currency=popup.currency,
                reference=reference,
                memo=f"Application fee – {popup.name}",
                portal_base_override=portal_base,
                success_path=success_path,
                cancel_path=cancel_path,
                success_behavior=popup.simplefi_success_behavior,
            )
            logger.info(
                "SimpleFI application fee payment created: application_id={} external_id={} provider_status={} checkout_url={}",
                application.id,
                simplefi_response.id,
                simplefi_response.status,
                simplefi_response.checkout_url,
            )
        except Exception as e:
            logger.error(f"Failed to create SimpleFI fee payment: {e}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to create payment with payment provider",
            ) from e

        # 6. Create Payment with payment_type=APPLICATION_FEE, no PaymentProducts
        payment = Payments(
            tenant_id=application.tenant_id,
            application_id=application.id,
            popup_id=application.popup_id,
            buyer_human_id=application.human_id,
            sales_flow_id=application.sales_flow_id,
            status=simplefi_response.status,
            amount=fee_amount,
            currency=popup.currency,
            external_id=simplefi_response.id,
            checkout_url=simplefi_response.checkout_url,
            source=PaymentSource.SIMPLEFI.value,
            payment_type=PaymentType.APPLICATION_FEE.value,
        )
        session.add(payment)
        session.commit()
        session.refresh(payment)

        logger.info(
            "Application fee payment persisted: payment_id={} application_id={} external_id={} status={} amount={}",
            payment.id,
            payment.application_id,
            payment.external_id,
            payment.status,
            payment.amount,
        )

        return payment

    def find_by_popup(
        self,
        session: Session,
        popup_id: uuid.UUID,
        skip: int = 0,
        limit: int = 100,
        status_filter: PaymentStatus | None = None,
        search: str | None = None,
        sort_by: str | None = None,
        sort_order: str = "desc",
        filters: PaymentFilters | None = None,
    ) -> tuple[list[Payments], int]:
        """Find payments by popup_id via the denormalized popup_id column.

        Covers both application-based payments (popup_id backfilled) and
        direct-sale payments (popup_id set at creation, no application_id).

        ``filters`` is a validated PaymentFilters group compiled to one
        boolean expression and ANDed with the legacy params.
        """
        statement = select(Payments).where(Payments.popup_id == popup_id)
        if status_filter:
            statement = statement.where(Payments.status == status_filter.value)

        if filters is not None:
            filter_expression = build_filter_expression(
                filters, Payments, _payment_filter_override
            )
            if filter_expression is not None:
                statement = statement.where(filter_expression)

        normalized_search = search.strip() if search else ""
        if normalized_search:
            pattern = f"%{normalized_search}%"
            attendee_match = (
                select(PaymentProducts.payment_id)
                .join(Attendees, PaymentProducts.attendee_id == Attendees.id)
                .outerjoin(Humans, Attendees.human_id == Humans.id)
                .where(
                    PaymentProducts.payment_id == Payments.id,
                    or_(
                        Attendees.name.ilike(pattern),
                        Attendees.email.ilike(pattern),
                        Humans.email.ilike(pattern),
                    ),
                )
                .exists()
            )
            application_buyer_match = (
                select(Applications.id)
                .join(Humans, Applications.human_id == Humans.id)
                .where(
                    Applications.id == Payments.application_id,
                    or_(
                        Humans.email.ilike(pattern),
                        Humans.first_name.ilike(pattern),
                        Humans.last_name.ilike(pattern),
                    ),
                )
                .exists()
            )
            statement = statement.where(
                or_(
                    Payments.external_id.ilike(pattern),
                    attendee_match,
                    application_buyer_match,
                )
            )

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        validated_sort = sort_by if sort_by in self.SORT_FIELDS else "created_at"
        statement = self._apply_sorting(statement, validated_sort, sort_order)
        statement = statement.offset(skip).limit(limit)
        statement = statement.options(
            selectinload(Payments.products_snapshot)  # ty: ignore[invalid-argument-type]
            .selectinload(PaymentProducts.attendee)  # ty: ignore[invalid-argument-type]
            .selectinload(Attendees.human),  # ty: ignore[invalid-argument-type]
            selectinload(Payments.products_snapshot).selectinload(  # ty: ignore[invalid-argument-type]
                PaymentProducts.recipient  # ty: ignore[invalid-argument-type]
            ),
            selectinload(Payments.recipients),  # ty: ignore[invalid-argument-type]
            selectinload(Payments.application).selectinload(  # ty: ignore[invalid-argument-type]
                Applications.human  # ty: ignore[invalid-argument-type]
            ),
        )
        results = list(session.exec(statement).all())

        return results, total

    def find_by_filter(
        self,
        session: Session,
        filters: PaymentFilter,
        skip: int = 0,
        limit: int = 100,
        sort_by: str | None = None,
        sort_order: str = "desc",
    ) -> tuple[list[Payments], int]:
        """Find payments with filters."""
        statement = select(Payments)

        if filters.application_id:
            statement = statement.where(
                Payments.application_id == filters.application_id
            )
        if filters.external_id:
            statement = statement.where(Payments.external_id == filters.external_id)
        if filters.status:
            statement = statement.where(Payments.status == filters.status.value)

        count_statement = select(func.count()).select_from(statement.subquery())
        total = session.exec(count_statement).one()

        validated_sort = sort_by if sort_by in self.SORT_FIELDS else "created_at"
        statement = self._apply_sorting(statement, validated_sort, sort_order)
        statement = statement.offset(skip).limit(limit)
        statement = statement.options(
            selectinload(Payments.products_snapshot)  # ty: ignore[invalid-argument-type]
            .selectinload(PaymentProducts.attendee)  # ty: ignore[invalid-argument-type]
            .selectinload(Attendees.human),  # ty: ignore[invalid-argument-type]
            selectinload(Payments.products_snapshot).selectinload(  # ty: ignore[invalid-argument-type]
                PaymentProducts.recipient  # ty: ignore[invalid-argument-type]
            ),
            selectinload(Payments.recipients),  # ty: ignore[invalid-argument-type]
            selectinload(Payments.application).selectinload(  # ty: ignore[invalid-argument-type]
                Applications.human  # ty: ignore[invalid-argument-type]
            ),
        )
        results = list(session.exec(statement).all())

        return results, total

    def _validate_application(self, application: Applications) -> None:
        """Validate that the application is in a valid state for payment.

        Applications must be ACCEPTED before any products can be purchased.
        This implements purchase gating based on the approval strategy.
        """
        if application.status != ApplicationStatus.ACCEPTED.value:
            # Expected client-side refusal (403), not a backend failure: keep it
            # below ERROR so it stays out of error tracking.
            logger.warning(
                "Purchase refused: application {} is not accepted (status: {})",
                application.id,
                application.status,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Application must be accepted before purchasing products",
            )

    def _validate_ticket_sales_open(
        self, session: Session, application: Applications
    ) -> None:
        """An accepted applicant still waits while the flow's sales are not open.

        Runs on preview and on create (create previews first), so neither a
        quote nor a purchase gets through before the organiser opens sales.
        """
        from app.api.sales_flow.crud import sales_flows_crud  # noqa: PLC0415
        from app.api.sales_flow.models import SalesFlows  # noqa: PLC0415
        from app.api.sales_flow.resolver import (  # noqa: PLC0415
            assert_ticket_sales_open,
        )

        flow = (
            session.get(SalesFlows, application.sales_flow_id)
            if application.sales_flow_id is not None
            else sales_flows_crud.get_default_flow(session, application.popup_id)
        )
        if flow is not None:
            assert_ticket_sales_open(flow)

    def _validate_products(
        self,
        session: Session,
        requested_products: list[PaymentProductRequest],
        application: Applications,
    ) -> list[Products]:
        """Validate that all requested products are valid and active."""
        product_ids = [p.product_id for p in requested_products]
        statement = select(Products).where(
            Products.id.in_(product_ids),  # type: ignore[attr-defined]
            Products.popup_id == application.popup_id,
            Products.is_active == True,  # noqa: E712
            Products.deleted_at.is_(None),  # type: ignore[attr-defined]
        )
        valid_products = list(session.exec(statement).all())

        if {p.id for p in valid_products} != set(product_ids):
            logger.warning(
                "Some products are not available. Requested: {}, Valid: {}",
                product_ids,
                [p.id for p in valid_products],
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Some products are not available or inactive",
            )

        # Reject products outside their sale window. The portal renders the
        # cart client-side, so this is the authoritative gate that closes the
        # stale-tab loophole — and it enforces precise cutoffs such as
        # meal-plan order deadlines (``sale_ends_at`` carries a full datetime).
        # Only the time window is checked here; ``sold_out`` is left to the
        # atomic stock decrement downstream (which raises 409), preserving the
        # existing out-of-stock contract.
        for product in valid_products:
            state = derive_product_state(product)
            if state in (ProductSaleState.ended, ProductSaleState.upcoming):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"Product '{product.name}' is not on sale "
                        f"(state: {state.value})"
                    ),
                )

        return valid_products

    def _validate_max_per_order(
        self,
        requested_products: list[PaymentProductRequest],
        valid_products: list[Products],
    ) -> None:
        """Validate that no line item exceeds the product's max_per_order cap.

        Pure in-memory check — no DB access. Raises HTTP 422 on violation.
        Called BEFORE any stock decrement so the failure is cheap and clean.
        """
        products_map = {p.id: p for p in valid_products}
        for req in requested_products:
            product = products_map.get(req.product_id)
            if product is None:
                continue
            if (
                product.max_per_order is not None
                and req.quantity > product.max_per_order
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        f"Quantity {req.quantity} exceeds max_per_order "
                        f"({product.max_per_order}) for '{product.name}'"
                    ),
                )

    def _decrement_total_stocks(
        self,
        session: Session,
        requested_products: list[PaymentProductRequest],
        valid_products: list[Products],
    ) -> None:
        """Atomically decrement total_stock_remaining for each requested product.

        Aggregates quantities per product (multiple line items for the same product
        are summed), then issues one atomic UPDATE per product via
        `products_crud.decrement_total_stock`. No-op for products with NULL cap
        (unlimited). Raises HTTP 409 if any product is sold out.

        Caller's transaction rolls back on any exception.
        """
        from app.api.product.crud import products_crud

        products_map = {p.id: p for p in valid_products}

        # Aggregate quantities per product
        qty_map: dict[uuid.UUID, int] = {}
        for req in requested_products:
            if req.product_id in products_map:
                qty_map[req.product_id] = qty_map.get(req.product_id, 0) + req.quantity

        for product_id, qty in qty_map.items():
            products_crud.decrement_total_stock(session, product_id, qty)

    def _validate_attendees(
        self,
        session: Session,
        requested_products: list[PaymentProductRequest],
        application: Applications,
    ) -> None:
        """Validate that all attendees belong to this application."""
        attendee_ids = {
            product.attendee_id
            for product in requested_products
            if product.attendee_id is not None
        }
        if not attendee_ids:
            return
        statement = select(Attendees).where(
            Attendees.id.in_(attendee_ids),  # type: ignore[attr-defined]
            Attendees.application_id == application.id,
        )
        valid_attendees = list(session.exec(statement).all())

        if len(valid_attendees) != len(attendee_ids):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Some attendees do not belong to this application",
            )

    @staticmethod
    def _recipient_error() -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Recipient is not valid for this payment",
        )

    def _validate_recipient_requests(
        self,
        session: Session,
        recipients: list[PaymentRecipientRequest],
        lines: Any,
        products: list[Products],
        *,
        buyer_human_id: uuid.UUID,
        tenant_id: uuid.UUID,
        popup_id: uuid.UUID,
        application_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
    ) -> list[PaymentRecipientRequest]:
        """Validate every referenced recipient and select recipient-owned snapshots."""
        products_by_id = {product.id: product for product in products}
        recipients_by_key = {
            recipient.recipient_key: recipient for recipient in recipients
        }
        if len(recipients_by_key) != len(recipients):
            raise self._recipient_error()
        referenced: set[str] = set()
        snapshot_keys: set[str] = set()
        product_role_eligibility = (
            flow_product_recipient_category_ids(session, sales_flow_id, popup_id)
            if sales_flow_id is not None
            else {}
        )
        if sales_flow_id is not None:
            from app.api.ticketing_step.models import TicketingSteps

            has_ticket_recipient_config = (
                session.exec(
                    select(TicketingSteps.id).where(
                        TicketingSteps.sales_flow_id == sales_flow_id,
                        TicketingSteps.popup_id == popup_id,
                        TicketingSteps.is_enabled == True,  # noqa: E712
                        TicketingSteps.template == "ticket-select",
                    )
                ).first()
                is not None
            )
        else:
            has_ticket_recipient_config = False
        payment_context = Payments(
            tenant_id=tenant_id,
            popup_id=popup_id,
            buyer_human_id=buyer_human_id,
            application_id=application_id,
            sales_flow_id=sales_flow_id,
        )
        for line in lines:
            product = products_by_id.get(line.product_id)
            if product is None:
                raise self._recipient_error()
            accepts_recipient = self._product_accepts_recipient(
                session, product, sales_flow_id=sales_flow_id
            )
            if accepts_recipient and (
                (line.attendee_id is None) == (line.recipient_key is None)
            ):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Payment product identity is not valid",
                )
            recipient = recipients_by_key.get(line.recipient_key)
            if line.recipient_key is not None:
                referenced.add(line.recipient_key)
                if accepts_recipient:
                    snapshot_keys.add(line.recipient_key)
            self._resolve_unit_recipient(
                session, payment_context, line, product, recipient
            )

        validated = [
            recipient
            for recipient in recipients
            if recipient.recipient_key in referenced
        ]
        if referenced - set(recipients_by_key):
            raise self._recipient_error()
        if (
            session.exec(
                select(Humans.id).where(
                    Humans.id == buyer_human_id,
                    Humans.tenant_id == tenant_id,
                )
            ).first()
            is None
        ):
            raise self._recipient_error()

        attendee_ids = {
            recipient.existing_attendee_id
            for recipient in validated
            if recipient.existing_attendee_id is not None
        }
        attendees_by_id = {
            attendee.id: attendee
            for attendee in session.exec(
                select(Attendees).where(
                    Attendees.id.in_(attendee_ids),  # type: ignore[attr-defined]
                    Attendees.tenant_id == tenant_id,
                    Attendees.popup_id == popup_id,
                )
            ).all()
        }
        historical_category_ids = {
            attendee.category_id
            for attendee in attendees_by_id.values()
            if attendee.category_id is not None
        }
        historical_primary_category_ids = set(
            session.exec(
                select(AttendeeCategories.id).where(
                    AttendeeCategories.id.in_(historical_category_ids),  # type: ignore[attr-defined]
                    AttendeeCategories.tenant_id == tenant_id,
                    AttendeeCategories.popup_id == popup_id,
                    AttendeeCategories.is_primary.is_(True),  # type: ignore[union-attr]
                )
            ).all()
        )
        application_is_owned_by_buyer = (
            application_id is not None
            and session.exec(
                select(Applications.id).where(
                    Applications.id == application_id,
                    Applications.human_id == buyer_human_id,
                    Applications.tenant_id == tenant_id,
                    Applications.popup_id == popup_id,
                )
            ).first()
            is not None
        )
        legacy_self_attendee_ids = {
            attendee.id
            for attendee in attendees_by_id.values()
            if application_is_owned_by_buyer
            and attendee.application_id == application_id
            and attendee.human_id is None
            and attendee.managed_by_human_id in (None, buyer_human_id)
            and (
                attendee.category_id is None
                or attendee.category_id in historical_primary_category_ids
            )
        }
        primary_category = (
            session.exec(
                select(AttendeeCategories).where(
                    AttendeeCategories.sales_flow_id == sales_flow_id,
                    AttendeeCategories.tenant_id == tenant_id,
                    AttendeeCategories.popup_id == popup_id,
                    AttendeeCategories.is_primary.is_(True),  # type: ignore[union-attr]
                    AttendeeCategories.deleted_at.is_(None),  # type: ignore[union-attr]
                )
            ).first()
            if sales_flow_id is not None
            else None
        )
        primary_category_id = primary_category.id if primary_category else None
        primary_role_recipient_keys: set[str] = set()

        for recipient in validated:
            if recipient.human_id is not None and recipient.human_id != buyer_human_id:
                raise self._recipient_error()
            if recipient.human_id is not None and recipient.existing_attendee_id:
                raise self._recipient_error()
            legacy_self = recipient.existing_attendee_id in legacy_self_attendee_ids
            uses_primary_role = recipient.human_id == buyer_human_id or legacy_self
            if uses_primary_role:
                primary_role_recipient_keys.add(recipient.recipient_key)
                if recipient.category_id is None:
                    recipient.category_id = primary_category_id

        recipient_identities = [
            self._recipient_person_identity(recipient) for recipient in validated
        ]
        if len(recipient_identities) != len(set(recipient_identities)):
            raise self._recipient_error()

        category_ids = {
            recipient.category_id
            for recipient in validated
            if recipient.category_id is not None
        }
        categories_by_id = {
            category.id: category
            for category in session.exec(
                select(AttendeeCategories).where(
                    AttendeeCategories.id.in_(category_ids),  # type: ignore[attr-defined]
                    AttendeeCategories.tenant_id == tenant_id,
                    AttendeeCategories.popup_id == popup_id,
                    AttendeeCategories.deleted_at.is_(None),  # type: ignore[union-attr]
                )
            ).all()
        }

        for recipient in validated:
            category = categories_by_id.get(recipient.category_id)
            if recipient.category_id is not None and (
                category is None
                or (
                    sales_flow_id is not None
                    and category.sales_flow_id != sales_flow_id
                )
            ):
                raise self._recipient_error()
            if (
                recipient.recipient_key in primary_role_recipient_keys
                and recipient.category_id != primary_category_id
            ):
                raise self._recipient_error()
            if (
                category is not None
                and recipient.recipient_key not in primary_role_recipient_keys
                and category.is_primary
            ):
                raise self._recipient_error()
            existing = attendees_by_id.get(recipient.existing_attendee_id)
            if recipient.existing_attendee_id is not None:
                accessible = attendees_crud.get_for_human_popup(
                    session,
                    attendee_id=recipient.existing_attendee_id,
                    human_id=buyer_human_id,
                    popup_id=popup_id,
                    tenant_id=tenant_id,
                )
                if existing is None or accessible is None:
                    raise self._recipient_error()
                if existing.human_id == buyer_human_id:
                    raise self._recipient_error()

            if category is not None:
                validate_required_fields(
                    category.required_fields or [],
                    {
                        **recipient.profile_snapshot,
                        "name": recipient.name,
                        "email": str(recipient.email) if recipient.email else None,
                    },
                )
            for line in lines:
                if line.recipient_key != recipient.recipient_key:
                    continue
                product = products_by_id[line.product_id]
                if (
                    sales_flow_id is not None
                    and (product.category or "").lower() == "ticket"
                ):
                    allowed_roles = product_role_eligibility.get(product.id)
                    if (
                        has_ticket_recipient_config
                        and product.id not in product_role_eligibility
                    ):
                        raise self._recipient_error()
                    if (
                        product.id in product_role_eligibility
                        and allowed_roles is not None
                        and recipient.category_id not in allowed_roles
                    ):
                        raise self._recipient_error()
        selected = [
            recipient
            for recipient in validated
            if recipient.recipient_key in snapshot_keys
        ]
        if application_id is not None and sales_flow_id is not None:
            self._enforce_recipient_category_limits(
                session,
                application_id=application_id,
                sales_flow_id=sales_flow_id,
                current_recipients=selected,
                categories_by_id=categories_by_id,
            )
        return selected

    @staticmethod
    def _recipient_person_identity(
        recipient: PaymentRecipientRequest | PaymentRecipients,
    ) -> tuple[str, str]:
        if recipient.human_id is not None:
            return ("human", str(recipient.human_id))
        attendee_id = getattr(recipient, "attendee_id", None)
        if attendee_id is not None or recipient.existing_attendee_id is not None:
            return ("attendee", str(attendee_id or recipient.existing_attendee_id))
        return ("draft", recipient.recipient_key)

    def _enforce_recipient_category_limits(
        self,
        session: Session,
        *,
        application_id: uuid.UUID,
        sales_flow_id: uuid.UUID,
        current_recipients: list[PaymentRecipientRequest | PaymentRecipients],
        categories_by_id: dict[uuid.UUID, AttendeeCategories],
    ) -> None:
        capped_categories = {
            category_id: category
            for category_id, category in categories_by_id.items()
            if category.max_per_application is not None
        }
        if not capped_categories:
            return

        approved_recipients = list(
            session.exec(
                select(PaymentRecipients)
                .join(Payments, Payments.id == PaymentRecipients.payment_id)
                .join(
                    PaymentProducts,
                    PaymentProducts.payment_recipient_id == PaymentRecipients.id,
                )
                .where(
                    Payments.application_id == application_id,
                    Payments.sales_flow_id == sales_flow_id,
                    Payments.status == PaymentStatus.APPROVED.value,
                    PaymentProducts.payment_id == Payments.id,
                    PaymentRecipients.category_id.in_(  # type: ignore[attr-defined]
                        capped_categories
                    ),
                )
                .distinct()
            ).all()
        )
        identities_by_category: dict[uuid.UUID, set[tuple[str, str]]] = {
            category_id: set() for category_id in capped_categories
        }
        for recipient in approved_recipients:
            if recipient.category_id in identities_by_category:
                identities_by_category[recipient.category_id].add(
                    self._recipient_person_identity(recipient)
                )
        for recipient in current_recipients:
            if recipient.category_id in identities_by_category:
                identities_by_category[recipient.category_id].add(
                    self._recipient_person_identity(recipient)
                )

        for category_id, category in capped_categories.items():
            identities = identities_by_category[category_id]
            if len(identities) > category.max_per_application:
                raise self._recipient_error()

    def _enforce_payment_recipient_limits_for_approval(
        self, session: Session, payment: Payments
    ) -> None:
        """Recheck cumulative recipient limits at the approval boundary."""
        if payment.application_id is None or payment.sales_flow_id is None:
            return

        application_id = session.exec(
            select(Applications.id)
            .where(
                Applications.id == payment.application_id,
                Applications.tenant_id == payment.tenant_id,
                Applications.popup_id == payment.popup_id,
                Applications.sales_flow_id == payment.sales_flow_id,
            )
            .with_for_update()
        ).first()
        if application_id is None:
            raise self._fulfillment_error()

        current_recipients = list(
            session.exec(
                select(PaymentRecipients)
                .join(
                    PaymentProducts,
                    PaymentProducts.payment_recipient_id == PaymentRecipients.id,
                )
                .where(
                    PaymentRecipients.payment_id == payment.id,
                    PaymentProducts.payment_id == payment.id,
                )
                .distinct()
            ).all()
        )
        category_ids = {
            recipient.category_id
            for recipient in current_recipients
            if recipient.category_id is not None
        }
        if not category_ids:
            return

        categories_by_id = {
            category.id: category
            for category in session.exec(
                select(AttendeeCategories).where(
                    AttendeeCategories.id.in_(category_ids),  # type: ignore[attr-defined]
                    AttendeeCategories.tenant_id == payment.tenant_id,
                    AttendeeCategories.popup_id == payment.popup_id,
                    AttendeeCategories.sales_flow_id == payment.sales_flow_id,
                    AttendeeCategories.deleted_at.is_(None),  # type: ignore[union-attr]
                )
            ).all()
        }
        self._enforce_recipient_category_limits(
            session,
            application_id=payment.application_id,
            sales_flow_id=payment.sales_flow_id,
            current_recipients=current_recipients,
            categories_by_id=categories_by_id,
        )

    def _validate_open_attendee_lines(
        self,
        session: Session,
        lines: Any,
        products: list[Products],
        *,
        buyer_human_id: uuid.UUID,
        tenant_id: uuid.UUID,
        popup_id: uuid.UUID,
        sales_flow_id: uuid.UUID | None = None,
    ) -> None:
        """Validate explicit legacy attendee lines in open checkout."""
        attendee_ids = {line.attendee_id for line in lines if line.attendee_id}
        if not attendee_ids:
            return
        attendees = {
            attendee.id: attendee
            for attendee in session.exec(
                select(Attendees).where(Attendees.id.in_(attendee_ids))  # type: ignore[attr-defined]
            ).all()
        }
        products_by_id = {product.id: product for product in products}
        for line in lines:
            if line.attendee_id is None:
                continue
            attendee = attendees.get(line.attendee_id)
            product = products_by_id.get(line.product_id)
            if attendee is None or product is None:
                raise self._recipient_error()
            self._resolve_unit_recipient(
                session,
                Payments(
                    tenant_id=tenant_id,
                    popup_id=popup_id,
                    buyer_human_id=buyer_human_id,
                    sales_flow_id=sales_flow_id,
                ),
                line,
                product,
            )

    @staticmethod
    def _product_accepts_recipient(
        session: Session,
        product: Products,
        *,
        sales_flow_id: uuid.UUID | None,
    ) -> bool:
        if product.managed_by == PRODUCT_MANAGED_BY_ACCOMMODATION:
            return True
        if (product.category or "").lower() == "ticket":
            return True
        if sales_flow_id is None:
            return False
        from app.api.ticketing_step.models import TicketingSteps

        configs = session.exec(
            select(TicketingSteps.template_config).where(
                TicketingSteps.popup_id == product.popup_id,
                TicketingSteps.sales_flow_id == sales_flow_id,
                TicketingSteps.template == "meal-plan-select",
                TicketingSteps.is_enabled == True,  # noqa: E712
            )
        ).all()
        matches = sum(
            str(item.get("product_id")) == str(product.id)
            for config in configs
            for section in (config or {}).get("sections") or []
            for item in section.get("products") or []
        )
        return matches == 1

    def _resolve_unit_recipient(
        self,
        session: Session,
        payment: Payments,
        line: Any,
        product: Products,
        recipient: PaymentRecipientRequest | PaymentRecipients | None = None,
    ) -> Attendees | None:
        """Resolve self or centrally authorized existing-attendee identity."""
        selected_id = line.attendee_id or (
            recipient.existing_attendee_id if recipient is not None else None
        )
        has_recipient = selected_id is not None or recipient is not None
        is_validated_snapshot = isinstance(recipient, PaymentRecipients)
        if not is_validated_snapshot and not self._product_accepts_recipient(
            session, product, sales_flow_id=payment.sales_flow_id
        ):
            if has_recipient:
                raise self._recipient_error()
            return None
        if recipient is not None and recipient.human_id is not None:
            if (
                recipient.existing_attendee_id is not None
                or payment.buyer_human_id is None
                or recipient.human_id != payment.buyer_human_id
            ):
                raise self._recipient_error()
            if selected_id is not None:
                # Approval stores the resolved attendee on both the snapshot
                # and its lines. Reconciliation may reuse only that binding.
                if (
                    not isinstance(recipient, PaymentRecipients)
                    or selected_id != recipient.attendee_id
                ):
                    raise self._recipient_error()
            else:
                attendee = session.exec(
                    select(Attendees)
                    .where(
                        Attendees.tenant_id == payment.tenant_id,
                        Attendees.popup_id == payment.popup_id,
                        Attendees.human_id == recipient.human_id,
                    )
                    .order_by(Attendees.created_at, Attendees.id)
                ).first()
                if attendee is None:
                    return None
                selected_id = attendee.id
        if selected_id is None:
            return None

        attendee = session.get(Attendees, selected_id)
        if (
            attendee is None
            or attendee.tenant_id != payment.tenant_id
            or attendee.popup_id != payment.popup_id
        ):
            raise self._recipient_error()
        buyer_human_id = payment.buyer_human_id
        if (
            buyer_human_id is None
            or session.exec(
                select(Humans.id).where(
                    Humans.id == buyer_human_id,
                    Humans.tenant_id == payment.tenant_id,
                )
            ).first()
            is None
        ):
            raise self._recipient_error()
        if attendee.human_id == buyer_human_id:
            return attendee
        authorized = attendees_crud.get_for_human_popup(
            session,
            attendee_id=attendee.id,
            human_id=buyer_human_id,
            popup_id=payment.popup_id,
            tenant_id=payment.tenant_id,
        )
        if authorized is None:
            raise self._recipient_error()
        return attendee

    @staticmethod
    def _snapshot_recipients(
        session: Session,
        payment: Payments,
        recipients: list[PaymentRecipientRequest],
    ) -> dict[str, PaymentRecipients]:
        snapshots: dict[str, PaymentRecipients] = {}
        for recipient in recipients:
            snapshot = PaymentRecipients(
                tenant_id=payment.tenant_id,
                payment_id=payment.id,
                recipient_key=recipient.recipient_key,
                human_id=recipient.human_id,
                existing_attendee_id=recipient.existing_attendee_id,
                name=recipient.name,
                email=str(recipient.email) if recipient.email else None,
                category_id=recipient.category_id,
                profile_snapshot=recipient.profile_snapshot.copy(),
            )
            session.add(snapshot)
            snapshots[recipient.recipient_key] = snapshot
        session.flush()
        return snapshots

    def _calculate_insurance(
        self,
        session: Session,
        requested_products: list[PaymentProductRequest],
        popup: "Popups | None" = None,
        sales_flow_id: uuid.UUID | None = None,
    ) -> Decimal:
        """Insurance for an order, from the fee settings of the flow it is in.

        The rate belongs to the flow being bought through, so a door can sell
        without insurance while another offers it. Zero when there is no popup
        to resolve a flow against, or when that flow has insurance off. The
        legacy per-product `insurance_percentage` is not read from this path.
        """
        if popup is None:
            return Decimal("0")

        product_ids = list({rp.product_id for rp in requested_products})
        statement = select(Products).where(
            Products.id.in_(product_ids),  # type: ignore[attr-defined]
            Products.deleted_at.is_(None),  # type: ignore[attr-defined]
        )
        product_models = {p.id: p for p in session.exec(statement).all()}

        product_quantity_pairs = [
            (product_models[rp.product_id], rp.quantity)
            for rp in requested_products
            if rp.product_id in product_models
        ]
        from app.api.sales_flow.resolver import config_for  # noqa: PLC0415

        return calculate_insurance_amount(
            config_for(
                session,
                sales_flow_id=sales_flow_id,
                popup_id=popup.id,
            ),
            product_quantity_pairs,
        )

    def _resolve_stays(
        self,
        session: Session,
        popup: Any,
        sales_flow_id: uuid.UUID,
        products: list[PaymentProductRequest],
    ) -> tuple[list[Any], dict[int, Decimal]]:
        """Validate and price the accommodation lines of a request, if any.

        A stay costs what its dates cost, so this has to run before the money
        math — both in the preview and in the real purchase, or the buyer would
        be shown one total and charged another. No-op for carts without a room.
        """
        if not any(accommodation_payments.is_accommodation_line(p) for p in products):
            return [], {}
        resolved = accommodation_payments.resolve_lines(
            session, popup, sales_flow_id, products
        )
        return resolved, accommodation_payments.line_prices(resolved)

    def _apply_discounts(
        self,
        session: Session,
        obj: PaymentCreate,
        application: Applications,
    ) -> PaymentPreview:
        """Calculate all discounts and return payment preview."""
        from app.api.sales_flow.resolver import config_for  # noqa: PLC0415

        discount_assigned = Decimal("0")

        response = PaymentPreview(
            application_id=application.id,
            products=obj.products,
            original_amount=Decimal("0"),
            amount=Decimal("0"),
            currency=application.popup.currency if application.popup else "USD",
            edit_passes=obj.edit_passes,
            discount_value=discount_assigned,
        )

        _resolved_stays, stay_prices = self._resolve_stays(
            session, application.popup, application.sales_flow_id, obj.products
        )
        standard_amount, non_discountable_amount = _calculate_amounts(
            session,
            obj.products,
            line_prices=stay_prices,
        )

        response.original_amount = standard_amount + non_discountable_amount
        response.amount, response.credit_applied = _calculate_price(
            standard_amount=standard_amount,
            non_discountable_amount=non_discountable_amount,
            discount_value=discount_assigned,
            application=application,
            edit_passes=obj.edit_passes,
        )

        # Check group discount
        if application.group:
            response.group_id = application.group.id
            group_discount = application.group.discount_percentage or Decimal("0")
            discounted_amount, discounted_credit_applied = _calculate_price(
                standard_amount=standard_amount,
                non_discountable_amount=non_discountable_amount,
                discount_value=group_discount,
                application=application,
                edit_passes=obj.edit_passes,
            )
            if discounted_amount < response.amount:
                response.amount = discounted_amount
                response.credit_applied = discounted_credit_applied
                response.discount_value = group_discount

        # Check coupon code. Skip when there is nothing discountable in the
        # cart — applying a coupon would be a no-op and risks burning a
        # single-use coupon for the buyer. Portal hides the input; this guards
        # crafted requests.
        if obj.coupon_code and standard_amount > Decimal("0"):
            coupon = coupons_crud.validate_coupon(
                session,
                code=obj.coupon_code,
                popup_id=application.popup_id,
                flow_id=application.sales_flow_id,
            )
            coupon_discount = Decimal(str(coupon.discount_value))
            discounted_amount, discounted_credit_applied = _calculate_price(
                standard_amount=standard_amount,
                non_discountable_amount=non_discountable_amount,
                discount_value=coupon_discount,
                application=application,
                edit_passes=obj.edit_passes,
            )
            if discounted_amount < response.amount:
                response.amount = discounted_amount
                response.credit_applied = discounted_credit_applied
                response.coupon_id = coupon.id
                response.coupon_code = coupon.code
                response.discount_value = coupon_discount

        # Check invite discount — read live from the invite row, same as the
        # group branch. application.discount_percentage is scholarship-only;
        # invite discounts must not ride on that column.
        if application.invite_id:
            from app.api.invite.crud import invites_crud

            invite = invites_crud.get_admin_created(session, application.invite_id)
            if invite and invite.discount_percentage:
                invite_discount = Decimal(str(invite.discount_percentage))
                discounted_amount, discounted_credit_applied = _calculate_price(
                    standard_amount=standard_amount,
                    non_discountable_amount=non_discountable_amount,
                    discount_value=invite_discount,
                    application=application,
                    edit_passes=obj.edit_passes,
                )
                if discounted_amount < response.amount:
                    response.amount = discounted_amount
                    response.credit_applied = discounted_credit_applied
                    response.discount_value = invite_discount
                    response.coupon_id = None
                    response.coupon_code = None
                    response.group_id = None

        # Check referral discount. Disabling blocks new uses, but applications
        # that already used the link keep their original benefit.
        if application.referral_id:
            from app.api.invite.crud import invites_crud as referrals_crud

            referral = referrals_crud.get_portal_created(
                session, application.referral_id
            )
            if referral and referral.discount_percentage:
                referral_discount = Decimal(str(referral.discount_percentage))
                discounted_amount, discounted_credit_applied = _calculate_price(
                    standard_amount=standard_amount,
                    non_discountable_amount=non_discountable_amount,
                    discount_value=referral_discount,
                    application=application,
                    edit_passes=obj.edit_passes,
                )
                if discounted_amount < response.amount:
                    response.amount = discounted_amount
                    response.credit_applied = discounted_credit_applied
                    response.discount_value = referral_discount
                    response.coupon_id = None
                    response.coupon_code = None
                    response.group_id = None

        # Check scholarship discount (last competitor — best-of-N)
        if (
            application.scholarship_status == ScholarshipStatus.APPROVED.value
            and application.discount_percentage
        ):
            scholarship_discount_pct = Decimal(str(application.discount_percentage))
            discounted_amount, discounted_credit_applied = _calculate_price(
                standard_amount=standard_amount,
                non_discountable_amount=non_discountable_amount,
                discount_value=scholarship_discount_pct,
                application=application,
                edit_passes=obj.edit_passes,
            )
            if discounted_amount <= response.amount:
                response.amount = discounted_amount
                response.credit_applied = discounted_credit_applied
                response.discount_value = scholarship_discount_pct
                response.coupon_id = None
                response.coupon_code = None
                response.group_id = None
                response.scholarship_discount = True

        # Capture pre-fee snapshot BEFORE any fees are added.
        # Both insurance and contribution must read from the same pre-fee baseline
        # so neither fee compounds the other (see design ADR-2).
        pre_fee_amount = response.amount

        # Calculate insurance if requested (application-flow only — POPUP-6).
        # If discounts dropped the order to $0, there is nothing left to insure,
        # so skip the calc even when the toggle was persisted as true.
        if obj.insurance and pre_fee_amount > Decimal("0"):
            popup = application.popup if application else None
            insurance_amount = self._calculate_insurance(
                session,
                obj.products,
                popup,
                sales_flow_id=application.sales_flow_id if application else None,
            )
            response.insurance_amount = insurance_amount
            response.amount += insurance_amount

        # Calculate contribution fee (mandatory when popup enables it — no buyer opt-in).
        # Uses the pre-fee snapshot so contribution base does not include insurance.
        popup = application.popup if application else None
        fees = (
            config_for(
                session,
                sales_flow_id=application.sales_flow_id,
                popup_id=application.popup_id,
            )
            if application
            else None
        )
        if fees and fees.contribution_enabled and fees.contribution_percentage:
            contribution_amount = calculate_contribution_amount(fees, pre_fee_amount)
            response.contribution_amount = contribution_amount
            response.amount += contribution_amount

        return response

    def preview_payment(
        self,
        session: Session,
        obj: PaymentCreate,
    ) -> PaymentPreview:
        """
        Preview a payment without creating it.

        Returns calculated amounts with discounts applied.
        """
        application = self._get_application_with_products(
            session,
            _require_application_id(obj.application_id),
        )
        if not application:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Application not found",
            )

        self._validate_application(application)
        self._validate_ticket_sales_open(session, application)
        valid_products = self._validate_products(session, obj.products, application)
        self._validate_attendees(session, obj.products, application)
        self._validate_recipient_requests(
            session,
            obj.recipients,
            obj.products,
            valid_products,
            buyer_human_id=application.human_id,
            tenant_id=application.tenant_id,
            popup_id=application.popup_id,
            application_id=application.id,
            sales_flow_id=application.sales_flow_id,
        )
        return self._apply_discounts(session, obj, application)

    def _find_recent_duplicate_payment(
        self,
        session: Session,
        application_id: uuid.UUID,
        obj: PaymentCreate,
        preview: PaymentPreview,
    ) -> Payments | None:
        """Return a recently-approved payment whose products and amount match
        the incoming request, or None.

        Used as an idempotency guard against double-submits, bfcache restores,
        and browser/network retries that re-fire an already-processed checkout.
        A legitimate second purchase by the same buyer (different products or
        outside the window) is left alone.
        """
        window_start = datetime.now(tz=UTC) - timedelta(
            seconds=self._DUPLICATE_WINDOW_SECONDS
        )

        incoming_fingerprint = sorted(
            (
                p.product_id,
                ("attendee", str(p.attendee_id))
                if p.attendee_id
                else ("recipient", p.recipient_key or ""),
                p.quantity,
            )
            for p in obj.products
        )
        referenced_recipient_keys = {
            product.recipient_key
            for product in obj.products
            if product.recipient_key is not None
        }
        incoming_recipients = {
            recipient.recipient_key: recipient.model_dump(mode="json")
            for recipient in obj.recipients
            if recipient.recipient_key in referenced_recipient_keys
        }

        candidates = list(
            session.exec(
                select(Payments)
                .where(
                    Payments.application_id == application_id,
                    Payments.status == PaymentStatus.APPROVED.value,
                    Payments.created_at >= window_start,
                    Payments.amount == preview.amount,
                )
                .options(
                    selectinload(Payments.products_snapshot),  # type: ignore[arg-type]
                    selectinload(Payments.recipients),  # type: ignore[arg-type]
                )
                .order_by(desc(Payments.created_at))
            ).all()
        )

        for candidate in candidates:
            snapshot = sorted(
                (
                    pp.product_id,
                    ("attendee", str(pp.attendee_id))
                    if pp.attendee_id
                    else ("recipient", pp.recipient_key or ""),
                    pp.quantity,
                )
                for pp in candidate.products_snapshot
            )
            candidate_recipients = {
                recipient.recipient_key: {
                    "recipient_key": recipient.recipient_key,
                    "human_id": str(recipient.human_id) if recipient.human_id else None,
                    "existing_attendee_id": str(recipient.existing_attendee_id)
                    if recipient.existing_attendee_id
                    else None,
                    "name": recipient.name,
                    "email": recipient.email,
                    "category_id": str(recipient.category_id)
                    if recipient.category_id
                    else None,
                    "profile_snapshot": recipient.profile_snapshot,
                }
                for recipient in candidate.recipients
            }
            if (
                snapshot == incoming_fingerprint
                and candidate_recipients == incoming_recipients
            ):
                return candidate

        return None

    def _get_application_with_products(
        self, session: Session, application_id: uuid.UUID
    ) -> Applications | None:
        """Get application with eager loaded attendees, products, and popup.

        This avoids N+1 queries when calculating credits, checking patreon status,
        and accessing popup settings (e.g., simplefi_api_key).
        """
        statement = (
            select(Applications)
            .where(Applications.id == application_id)
            .options(
                selectinload(Applications.attendees)  # type: ignore[arg-type]
                .selectinload(Attendees.attendee_products)  # ty: ignore[invalid-argument-type]
                .selectinload(AttendeeProducts.product),  # ty: ignore[invalid-argument-type]
                selectinload(Applications.human),  # type: ignore[arg-type]
                selectinload(Applications.group),  # type: ignore[arg-type]
                selectinload(Applications.popup),  # type: ignore[arg-type]
            )
        )
        return session.exec(statement).first()

    def _enforce_restrictions_for_application(
        self,
        session: Session,
        application_id: uuid.UUID,
        obj: "PaymentCreate",
    ) -> None:
        """sdd/sales-flows slice 12 (design D5/D6): restriction_rule +
        D3 flow-exclusivity gate for the authenticated purchase path
        (`create_payment`). Read-only — raises 403/404, never mutates.

        No-op (fail open, matching the anonymous path's own degrade
        precedent — slice 13 deviation #2) when the application has no
        resolvable flow, e.g. a legacy fixture popup built directly in the
        DB without task 5.0's default-flow provisioning.
        """
        from app.api.sales_flow.crud import sales_flows_crud
        from app.services.restrictions.context import build_context
        from app.services.restrictions.enforcement import assert_products_allowed

        application = self._get_application_with_products(session, application_id)
        if application is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Application not found",
            )

        flow = sales_flows_crud.get(session, application.sales_flow_id)
        if flow is None:
            return

        context = build_context(
            session,
            application.popup,
            flow,
            human=application.human,
            application=application,
        )
        assert_products_allowed(
            session,
            flow,
            application.popup,
            [p.product_id for p in obj.products],
            context,
        )

    # Idempotency window for duplicate-submit detection. Anything outside
    # this window is treated as a legitimate new purchase intent.
    _DUPLICATE_WINDOW_SECONDS = 300

    def resolve_application_payment_success_url(
        self,
        session: Session,
        payment: Payments,
        application: Applications,
        *,
        locale: str | None,
        return_context: str,
    ) -> str:
        """Resolve the approved application payment destination for the API."""
        from app.api.sales_flow.models import SalesFlows  # noqa: PLC0415

        flow = session.get(SalesFlows, application.sales_flow_id)
        if flow is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sales flow not found",
            )

        return _resolve_application_payment_success_url(
            flow,
            application,
            payment.id,
            items=[
                {
                    "title": line.product_name,
                    "qty": line.quantity,
                    "price": float(
                        line.effective_unit_price
                        if line.effective_unit_price is not None
                        else line.product_price
                    ),
                }
                for line in payment.products_snapshot
            ],
            amount=payment.amount,
            currency=payment.currency,
            locale=locale,
            return_context=return_context,
        )

    def create_payment(
        self,
        session: Session,
        obj: PaymentCreate,
        attribution: dict[str, str | None] | None = None,
        actor: AuditActor | None = None,
    ) -> tuple[Payments, PaymentPreview]:
        """
        Create a payment with all validations and discount calculations.

        For zero-amount payments, auto-approves and adds products directly.
        For paid payments, returns payment with checkout info from SimpleFI.

        Concurrent submissions for the same application are serialized via
        a row-level lock, and a request matching a recently-approved payment
        is short-circuited to that existing payment.

        ``actor`` is the AuditActor for the edit-passes audit event. When
        called from the portal, pass ``actor_from_human(current_human)`` so
        the passes.edited row carries the correct source and identity. When
        omitted (e.g. in background flows or tests that do not have a portal
        user), the system actor is used as the fallback.
        """
        from app.api.sales_flow.resolver import config_for  # noqa: PLC0415

        application_id = _require_application_id(obj.application_id)

        # Removed passes are omitted from edit requests, not sent with zero units.
        # Reject invalid lines before preview or superseding an existing payment.
        if any(product.quantity <= 0 for product in obj.products):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Each product quantity must be at least 1.",
            )

        # sdd/sales-flows slice 12 (design D5/D6, call-site table): the
        # restriction gate must run before the SUPERSEDE_PENDING_ENABLED
        # block AND before the FOR UPDATE application lock below — a
        # read-only check, so this is a separate, minimal fetch rather than
        # reordering the rest of this function's well-tested structure
        # (the full eager-loaded `application` is fetched again further
        # down, once the lock/duplicate-short-circuit machinery needs it).
        self._enforce_restrictions_for_application(session, application_id, obj)

        # Superseding a pending provider payment is destructive. Reject an
        # invalid recipient payload before that external cancellation, then
        # preview again under the application lock for authoritative pricing.
        self.preview_payment(session, obj)

        # ADR-2 supersede pre-step: cancel any prior PENDING SimpleFi payment
        # for this application BEFORE acquiring the application row lock and
        # BEFORE any new-payment reservation.  The SimpleFi cancel HTTP call
        # MUST NOT be made while holding a DB lock.  supersede_pending_payments
        # commits the hold release (PENDING → CANCELLED) before returning so
        # the subsequent reservation always sees freed coupon/stock/credit.
        from app.core.config import settings as _settings

        if _settings.SUPERSEDE_PENDING_ENABLED:
            self.supersede_pending_payments(session, application_id=application_id)

        # Serialize concurrent payment attempts for the same application.
        # Without this, double-submits and browser retries can produce
        # duplicate Payments + AttendeeProducts (see PR #182 follow-up).
        session.execute(
            text("SELECT id FROM applications WHERE id = :id FOR UPDATE"),
            {"id": application_id},
        )

        # ADR-2 post-lock sibling re-check: abort if a concurrent create_payment
        # call already created a new PENDING payment for the same application
        # between the supersede step above and this lock acquisition.  No
        # SimpleFi call is made under this lock.  Gated on the same flag as
        # supersede to restore pre-PR sequential-purchase behavior when disabled.
        if _settings.SUPERSEDE_PENDING_ENABLED:
            self._check_no_pending_sibling_by_application(session, application_id)

        preview = self.preview_payment(session, obj)

        # Idempotency short-circuit: if we just approved a payment with the
        # same products and amount for this application, return that one
        # instead of creating a duplicate. Stock counters, snapshot rows and
        # ticket inserts have already happened for the original.
        existing = self._find_recent_duplicate_payment(
            session, application_id, obj, preview
        )
        if existing is not None:
            logger.info(
                "Duplicate payment submit short-circuited: "
                "application={} matched existing payment={}",
                application_id,
                existing.id,
            )
            return existing, preview

        # Fetch products once for both validation and decrement helpers.
        product_ids = [p.product_id for p in obj.products]
        products_statement = select(Products).where(
            Products.id.in_(product_ids),  # type: ignore[attr-defined]
            Products.deleted_at.is_(None),  # type: ignore[attr-defined]
        )
        valid_products = list(session.exec(products_statement).all())

        # Validate per-order caps (in-memory, fail fast, 422 on violation).
        self._validate_max_per_order(obj.products, valid_products)

        # Validate patron-product rules: quantity=1, unit_price_override required,
        # resolve template_config and validate amount. Raises 422 on any violation.
        # Also rejects unit_price_override on non-patreon products.
        products_map_for_patron = {p.id: p for p in valid_products}
        popup_id_for_patron = valid_products[0].popup_id if valid_products else None
        patron_template_config: dict | None = None  # resolved lazily once
        for req_prod in obj.products:
            product = products_map_for_patron.get(req_prod.product_id)
            if product is None:
                continue
            is_patreon = product.category == "patreon"
            if is_patreon:
                if req_prod.quantity != 1:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="Patron products must be purchased one at a time.",
                    )
                if req_prod.unit_price_override is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="A donation amount is required for patron products.",
                    )
                if patron_template_config is None and popup_id_for_patron:
                    patron_template_config = resolve_patron_template_config(
                        session, popup_id_for_patron
                    )
                if patron_template_config is None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail=(
                            "This popup has no patron step configured. "
                            "Please set up a patron step before processing patron payments."
                        ),
                    )
                validate_patron_amount(
                    req_prod.unit_price_override, patron_template_config
                )
            else:
                if req_prod.unit_price_override is not None:
                    raise HTTPException(
                        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                        detail="unit_price_override is only allowed for patron products.",
                    )

        # Atomically decrement total-stock counters.
        self._decrement_total_stocks(session, obj.products, valid_products)

        # Use eager loading to avoid N+1 when accessing application relationships
        application = self._get_application_with_products(
            session,
            _require_application_id(obj.application_id),
        )
        if not application:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Application not found",
            )

        from app.api.sales_flow.models import SalesFlows  # noqa: PLC0415

        target_flow = session.get(SalesFlows, application.sales_flow_id)
        if target_flow is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Sales flow not found",
            )

        # Same resolution the preview just ran, repeated on purpose: it
        # re-validates the dates and re-quotes immediately before the rooms are
        # held, so a stay that became unbookable between preview and purchase is
        # refused rather than sold.
        resolved_stays, stay_prices = self._resolve_stays(
            session, application.popup, application.sales_flow_id, obj.products
        )

        # Block edit_passes when an installment plan is in flight on this
        # application. SimpleFi keeps charging the plan independent of our
        # state, so swapping passes would leave attendee products inconsistent
        # with money still being collected. Admin can manually cancel the
        # plan (PATCH status=cancelled) to unblock; completed/cancelled plans
        # don't trip this guard.
        if obj.edit_passes:
            active_plan = self._get_in_progress_installment_plan(
                session, application.id
            )
            if active_plan:
                logger.warning(
                    "Blocked edit_passes for application_id={}: in-progress installment plan payment_id={} (paid={}/{})",
                    application.id,
                    active_plan.id,
                    active_plan.installments_paid,
                    active_plan.installments_total,
                )
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        "Cannot edit passes while an installment plan is in "
                        "progress. Complete the plan or contact support to "
                        "cancel it."
                    ),
                )

        selected_recipients = self._validate_recipient_requests(
            session,
            obj.recipients,
            obj.products,
            valid_products,
            buyer_human_id=application.human_id,
            tenant_id=application.tenant_id,
            popup_id=application.popup_id,
            application_id=application.id,
            sales_flow_id=application.sales_flow_id,
        )

        # Handle zero or negative amount (credit covers cost)
        if preview.amount <= 0:
            current_stored_credit = _account_credit(application)
            # Attribute the movement to the human who triggered it (portal),
            # falling back to system for non-request callers. The source is a
            # give-up only when this is an actual edit; a plain purchase whose
            # stored credit covers the cart must read as "purchase".
            _settlement_actor = actor if actor is not None else actor_from_system()
            _settlement_source = "edit_passes" if obj.edit_passes else "purchase"
            if preview.amount < 0:
                # Surplus case: give-up credit (edit math) exceeded the new cart.
                # The surplus converts to persistent stored balance via the helper.
                # new_balance = -preview.amount (the leftover after covering the cart)
                # delta = new_balance - current_stored_credit (may be positive or negative)
                new_credit_balance = -preview.amount
                credit_delta = new_credit_balance - current_stored_credit
                # credit_applied is how much of the stored balance was consumed
                # (0 if the edit give-up alone covered everything and balance grew)
                credit_consumed = max(
                    Decimal("0"), current_stored_credit - new_credit_balance
                )
                if credit_delta != Decimal("0"):
                    adjust_application_credit(
                        session,
                        application,
                        credit_delta,
                        kind=AuditAction.CREDIT_GRANTED
                        if credit_delta > 0
                        else AuditAction.CREDIT_APPLIED,
                        source=_settlement_source,
                        actor=_settlement_actor,
                    )
                preview.credit_applied = credit_consumed
                preview.amount = Decimal("0")
            else:
                # Exact-zero case: all stored credit was consumed.
                if current_stored_credit > Decimal("0"):
                    adjust_application_credit(
                        session,
                        application,
                        -current_stored_credit,
                        kind=AuditAction.CREDIT_APPLIED,
                        source=_settlement_source,
                        actor=_settlement_actor,
                    )
                preview.credit_applied = current_stored_credit

            # Create payment record first so AttendeeProducts can link to it.
            payment = Payments(
                tenant_id=application.tenant_id,
                application_id=obj.application_id,
                popup_id=application.popup_id,
                buyer_human_id=application.human_id,
                # Provenance only (design D7) — the application's own flow.
                sales_flow_id=application.sales_flow_id,
                status=PaymentStatus.APPROVED.value,
                amount=preview.amount,
                insurance_amount=preview.insurance_amount,
                contribution_amount=preview.contribution_amount,
                currency=preview.currency,
                coupon_id=preview.coupon_id,
                coupon_code=preview.coupon_code,
                discount_value=preview.discount_value,
                edit_passes=obj.edit_passes,
                group_id=preview.group_id,
                credit_applied=preview.credit_applied,
                source=None,
                meta_fbc=(attribution or {}).get("fbc"),
                meta_fbp=(attribution or {}).get("fbp"),
                meta_client_ip=(attribution or {}).get("client_ip"),
                meta_client_user_agent=(attribution or {}).get("client_user_agent"),
                ga_client_id=(attribution or {}).get("ga_client_id"),
                ga_session_id=(attribution or {}).get("ga_session_id"),
            )
            session.add(payment)
            session.flush()
            recipient_snapshots = self._snapshot_recipients(
                session, payment, selected_recipients
            )

            # Emit passes.edited audit event for the edit-passes settlement.
            # Placed here (after flush, payment.id is available) so the row is
            # committed atomically with the payment. One record per settlement —
            # the zero/negative and positive-amount paths are mutually exclusive
            # (zero-branch returns early before the SimpleFi path), so there is
            # no double-fire risk between the two branches.
            if obj.edit_passes:
                _edit_actor = actor if actor is not None else actor_from_system()
                audit_logs_crud.record(
                    session,
                    tenant_id=application.tenant_id,
                    actor=_edit_actor,
                    action=AuditAction.PASSES_EDITED,
                    entity_type=AuditEntityType.HUMAN,
                    entity_id=application.human_id,
                    popup_id=application.popup_id,
                    details={"payment_id": str(payment.id)},
                )

            # Build product snapshots before approval so they're available
            # when AttendeeProducts are materialized in the finalizer.
            product_ids = [p.product_id for p in obj.products]
            prod_statement = select(Products).where(
                Products.id.in_(product_ids),  # type: ignore[attr-defined]
                Products.deleted_at.is_(None),  # type: ignore[attr-defined]
            )
            products_map = {p.id: p for p in session.exec(prod_statement).all()}

            # Reserve the rooms before the snapshot rows copy the metadata:
            # create_holds writes booking_id into each line. Zero-amount means
            # nothing will ever be charged, so the booking is confirmed outright
            # instead of waiting for a webhook that never fires.
            stay_bookings = accommodation_payments.create_holds(
                session,
                payment_id=payment.id,
                resolved=resolved_stays,
                lines=obj.products,
                confirmed=True,
                human_id=application.human_id,
                buyer_email=application.human.email if application.human else None,
            )

            for line_index, req_prod in enumerate(obj.products):
                product = products_map.get(req_prod.product_id)
                if product:
                    is_patreon = product.category == "patreon"
                    stay_price = stay_prices.get(line_index)
                    payment_product = PaymentProducts(
                        tenant_id=application.tenant_id,
                        payment_id=payment.id,
                        product_id=req_prod.product_id,
                        attendee_id=req_prod.attendee_id,
                        payment_recipient_id=(
                            recipient_snapshots[req_prod.recipient_key].id
                            if req_prod.recipient_key
                            else None
                        ),
                        quantity=req_prod.quantity,
                        product_name=product.name,
                        product_description=product.description,
                        product_price=Decimal("0") if is_patreon else product.price,
                        product_category=product.category or "",
                        requires_check_in_snapshot=product.requires_check_in,
                        product_currency=preview.currency,
                        effective_unit_price=req_prod.unit_price_override
                        if is_patreon
                        else stay_price,
                        purchase_metadata=req_prod.purchase_metadata,
                    )
                    session.add(payment_product)

            if stay_bookings:
                session.flush()
                accommodation_payments.attach_payment_products(
                    session, payment_id=payment.id, bookings=stay_bookings
                )

            # Redeem in the same transaction as credit settlement and fulfillment.
            if preview.coupon_id:
                coupons_crud.use_coupon(session, preview.coupon_id, commit=False)

            # Clear cart after successful purchase
            from app.api.cart.crud import carts_crud

            carts_crud.delete_by_human_popup(
                session,
                human_id=application.human_id,
                popup_id=application.popup_id,
                sales_flow_id=application.sales_flow_id,
            )

            session.add(application)

            # Shared finalizer: materializes AttendeeProducts and flushes.
            # Same code path as the anonymous open-ticketing flow and the
            # admin bulk-grant flow so they can't drift again.
            self._finalize_zero_amount_payment(
                session,
                payment,
                obj.products,
                replace_access=obj.edit_passes,
            )
            session.commit()
            session.refresh(payment)

            # Return payment with approved status
            preview.status = PaymentStatus.APPROVED.value
            return payment, preview

        # Use the flow override when present, otherwise inherit the popup key.
        from app.api.sales_flow.models import SalesFlows

        application_flow = (
            session.get(SalesFlows, application.sales_flow_id)
            if application.sales_flow_id
            else None
        )
        simplefi_api_key = (
            application_flow.simplefi_api_key if application_flow else None
        ) or (application.popup.simplefi_api_key if application.popup else None)
        if not simplefi_api_key:
            logger.error(
                "Popup {} does not have SimpleFI API key configured",
                application.popup_id,
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Payment provider not configured for this popup",
            )

        # Get product details for snapshot and SimpleFI reference
        product_ids = [p.product_id for p in obj.products]
        statement = select(Products).where(
            Products.id.in_(product_ids),  # type: ignore[attr-defined]
            Products.deleted_at.is_(None),  # type: ignore[attr-defined]
        )
        products_map = {p.id: p for p in session.exec(statement).all()}

        # Create SimpleFI payment request
        from app.services.simplefi import get_simplefi_client

        simplefi_client = get_simplefi_client(simplefi_api_key)

        # Build reference for SimpleFI (useful for debugging/tracking)
        reference = {
            "email": application.human.email if application.human else "",
            "application_id": str(application.id),
            "products": [
                {
                    "product_id": str(req_prod.product_id),
                    "name": products_map[req_prod.product_id].name
                    if req_prod.product_id in products_map
                    else "",
                    "quantity": req_prod.quantity,
                    "attendee_id": str(req_prod.attendee_id)
                    if req_prod.attendee_id
                    else None,
                    "recipient_key": req_prod.recipient_key,
                }
                for req_prod in obj.products
            ],
        }

        # Compute installment-plan eligibility for this payment. Edit-passes
        # deltas are always one-shot (see PR design — Option A); confirmed
        # in-flight plans are blocked by the guard above so we only see fresh
        # purchases here.
        popup = application.popup
        terms = config_for(
            session,
            sales_flow_id=application.sales_flow_id,
            popup_id=application.popup_id,
        )
        max_installments: int | None = None
        if (
            not obj.edit_passes
            and terms.installments_enabled
            and terms.installments_deadline is not None
            and terms.installments_max is not None
        ):
            computed = _calculate_max_installments(
                terms.installments_deadline,
                terms.installments_max,
                _installment_interval(terms),
                _installment_interval_count(terms),
            )
            if computed >= 2:
                max_installments = computed

        try:
            from app.api.tenant.utils import get_portal_url

            # An unscoped /passes/buy sends the buyer to the generic shop.
            # Use the application's own flow, never the popup's default flow.
            portal_base = get_portal_url(application.popup.tenant)
            cancel_path = (
                f"{portal_base}/portal/{application.popup.slug}/passes/buy"
                f"?flow={application.sales_flow_id}"
            )
            payment_id = uuid.uuid4()
            success_path = _resolve_application_payment_success_url(
                target_flow,
                application,
                payment_id,
                items=[
                    {
                        "title": products_map[line.product_id].name,
                        "qty": line.quantity,
                        "price": float(
                            line.unit_price_override
                            if line.unit_price_override is not None
                            else stay_prices.get(
                                index, products_map[line.product_id].price
                            )
                        ),
                    }
                    for index, line in enumerate(obj.products)
                ],
                amount=preview.amount,
                currency=preview.currency,
                locale=obj.locale,
                return_context=obj.return_context,
            )

            logger.info(
                "Creating SimpleFI pass payment: application_id={} popup_id={} tenant_id={} amount={} currency={} product_count={} coupon_code={} edit_passes={} insurance={} max_installments={}",
                application.id,
                application.popup_id,
                application.tenant_id,
                preview.amount,
                preview.currency,
                len(obj.products),
                obj.coupon_code,
                obj.edit_passes,
                obj.insurance,
                max_installments,
            )
            simplefi_response = simplefi_client.create_payment(
                **_simplefi_pricing_overrides(terms),
                amount=preview.amount,
                popup_slug=application.popup.slug,
                tenant_slug=application.popup.tenant.slug,
                currency=preview.currency,
                reference=reference,
                memo=application.popup.tenant.name,
                portal_base_override=portal_base,
                success_path=success_path,
                cancel_path=cancel_path,
                max_installments=max_installments,
                installment_interval=_installment_interval(terms),
                installment_interval_count=_installment_interval_count(terms),
                user_email=application.human.email if application.human else None,
                plan_name=popup.name,
                success_behavior=popup.simplefi_success_behavior,
            )
            logger.info(
                "SimpleFI pass payment created: application_id={} external_id={} provider_status={} checkout_url={} is_installment_plan={}",
                application.id,
                simplefi_response.id,
                simplefi_response.status,
                simplefi_response.checkout_url,
                simplefi_response.is_installment_plan,
            )
        except Exception as e:
            logger.error(f"Failed to create SimpleFI payment: {e}")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Failed to create payment with payment provider",
            ) from e

        # Create payment record with SimpleFI data. When the response signals
        # an installment plan, external_id is the installment_plan_id (not a
        # payment_request_id) and installments_total stays NULL until the
        # `installment_plan_activated` webhook delivers the buyer's pick.
        payment = Payments(
            id=payment_id,
            tenant_id=application.tenant_id,
            application_id=obj.application_id,
            popup_id=application.popup_id,
            buyer_human_id=application.human_id,
            # Provenance only (design D7) — the application's own flow.
            sales_flow_id=application.sales_flow_id,
            status=simplefi_response.status,
            amount=preview.amount,
            insurance_amount=preview.insurance_amount,
            contribution_amount=preview.contribution_amount,
            currency=preview.currency,
            coupon_id=preview.coupon_id,
            coupon_code=preview.coupon_code,
            discount_value=preview.discount_value,
            edit_passes=obj.edit_passes,
            group_id=preview.group_id,
            external_id=simplefi_response.id,
            checkout_url=simplefi_response.checkout_url,
            source=PaymentSource.SIMPLEFI.value,
            is_installment_plan=simplefi_response.is_installment_plan,
            installments_paid=0 if simplefi_response.is_installment_plan else None,
            # Set credit_applied atomically with row creation so there is no
            # window between INSERT and the separate assignment below where a
            # crash could leave credit debited but the payment row untagged.
            credit_applied=preview.credit_applied,
            meta_fbc=(attribution or {}).get("fbc"),
            meta_fbp=(attribution or {}).get("fbp"),
            meta_client_ip=(attribution or {}).get("client_ip"),
            meta_client_user_agent=(attribution or {}).get("client_user_agent"),
            ga_client_id=(attribution or {}).get("ga_client_id"),
            ga_session_id=(attribution or {}).get("ga_session_id"),
        )

        session.add(payment)
        session.flush()  # Get payment ID
        recipient_snapshots = self._snapshot_recipients(
            session, payment, selected_recipients
        )

        # Debit the application's credit balance at payment creation (reservation).
        # This must happen after flush so payment.id exists for the audit log.
        # Guard: only when credit was actually consumed (preview.credit_applied > 0).
        if preview.credit_applied > Decimal("0"):
            adjust_application_credit(
                session,
                application,
                -preview.credit_applied,
                kind=AuditAction.CREDIT_APPLIED,
                source="purchase",
                actor=actor if actor is not None else actor_from_system(),
                payment=payment,
            )

        # Emit passes.edited audit event for the edit-passes settlement.
        # Placed here (after flush, payment.id is available) so the row is
        # committed atomically with the PENDING payment creation. The zero/negative
        # branch returns before reaching this point, so one record is emitted
        # exactly once per successful settlement path.
        if obj.edit_passes:
            _edit_actor = actor if actor is not None else actor_from_system()
            audit_logs_crud.record(
                session,
                tenant_id=application.tenant_id,
                actor=_edit_actor,
                action=AuditAction.PASSES_EDITED,
                entity_type=AuditEntityType.HUMAN,
                entity_id=application.human_id,
                popup_id=application.popup_id,
                details={"payment_id": str(payment.id)},
            )

        # Hold the rooms before the snapshot rows copy the metadata, so each
        # line already carries its booking_id. Released automatically if the
        # payment expires or is cancelled.
        stay_bookings = accommodation_payments.create_holds(
            session,
            payment_id=payment.id,
            resolved=resolved_stays,
            lines=obj.products,
            hold_expires_at=datetime.now(UTC)
            + timedelta(minutes=_settings.PENDING_SWEEP_STALE_MINUTES),
            human_id=application.human_id,
            buyer_email=application.human.email if application.human else None,
        )

        # Create product snapshots
        for line_index, req_prod in enumerate(obj.products):
            product = products_map.get(req_prod.product_id)
            if product:
                is_patreon = product.category == "patreon"
                stay_price = stay_prices.get(line_index)
                payment_product = PaymentProducts(
                    tenant_id=application.tenant_id,
                    payment_id=payment.id,
                    product_id=req_prod.product_id,
                    attendee_id=req_prod.attendee_id,
                    payment_recipient_id=(
                        recipient_snapshots[req_prod.recipient_key].id
                        if req_prod.recipient_key
                        else None
                    ),
                    quantity=req_prod.quantity,
                    product_name=product.name,
                    product_description=product.description,
                    product_price=Decimal("0") if is_patreon else product.price,
                    product_category=product.category or "",
                    requires_check_in_snapshot=product.requires_check_in,
                    product_currency=preview.currency,
                    effective_unit_price=req_prod.unit_price_override
                    if is_patreon
                    else stay_price,
                    purchase_metadata=req_prod.purchase_metadata,
                )
                session.add(payment_product)

        if stay_bookings:
            session.flush()
            accommodation_payments.attach_payment_products(
                session, payment_id=payment.id, bookings=stay_bookings
            )

        # Increment coupon usage if used
        if preview.coupon_id:
            coupons_crud.use_coupon(session, preview.coupon_id)

        session.commit()
        session.refresh(payment)
        if simplefi_response.status == PaymentStatus.APPROVED.value:
            _schedule_committed_webhooks(session, payment)

        logger.info(
            "Pass payment persisted: payment_id={} application_id={} external_id={} status={} amount={} product_count={}",
            payment.id,
            payment.application_id,
            payment.external_id,
            payment.status,
            payment.amount,
            len(obj.products),
        )

        # Update preview with SimpleFI response data
        preview.status = simplefi_response.status
        preview.external_id = simplefi_response.id
        preview.checkout_url = simplefi_response.checkout_url

        return payment, preview

    def _direct_buyer_human_id(
        self, session: Session, payment: Payments
    ) -> uuid.UUID | None:
        """Resolve the buyer's human_id for a direct-sale payment via its attendee.

        Used to clear the open-checkout cart, which is now keyed by (human, popup)
        like the authenticated portal cart.
        """
        if payment.buyer_human_id is not None:
            return payment.buyer_human_id
        snapshot = payment.products_snapshot
        if not snapshot:
            return None
        attendee = session.get(Attendees, snapshot[0].attendee_id)
        if attendee is None:
            return None
        return attendee.human_id

    def approve_payment(
        self,
        session: Session,
        payment_id: uuid.UUID,
        *,
        settlement_currency: str | None = None,
        rate: Decimal | None = None,
        source: str | None = None,
        amount_charged: Decimal | None = None,
    ) -> Payments:
        """
        Approve a payment and add products to attendees.

        Called by provider webhooks and return-time reconciliation. Only the
        first committed approval schedules server-side Purchase notifications.
        All changes are committed atomically -- on failure, everything is rolled back.

        ``amount_charged`` is the provider-verified charged total. It is
        recorded when the payment has none yet, including on a replay over an
        already-approved payment, and never overwrites a recorded value.
        """
        payment = session.exec(
            select(Payments)
            .where(Payments.id == payment_id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).first()
        if not payment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payment not found",
            )
        try:
            if payment.status not in (
                PaymentStatus.PENDING.value,
                PaymentStatus.APPROVED.value,
            ):
                raise self._invalid_transition(payment.status, PaymentStatus.APPROVED)
            was_approved = payment.status == PaymentStatus.APPROVED.value
            if not was_approved:
                self._enforce_payment_recipient_limits_for_approval(session, payment)
            # Set payment fields directly (no intermediate commit)
            payment.status = PaymentStatus.APPROVED.value
            if not payment.currency:
                payment.currency = "USD"
            payment.settlement_currency = (
                settlement_currency or payment.settlement_currency
            )
            if rate is not None:
                payment.rate = rate
            if source is not None:
                payment.source = source
            self._record_amount_charged(payment, amount_charged)
            session.add(payment)

            self._reconcile_payment_fulfillment(
                session,
                payment,
                replace_access=payment.edit_passes and not was_approved,
            )

            # Clear cart after successful payment. Application flow clears by
            # human; direct-sale (open checkout) clears the anonymous cart by the
            # buyer email so a returning buyer never restores an already-paid cart.
            from app.api.cart.crud import carts_crud

            if not was_approved and payment.application:
                carts_crud.delete_by_human_popup(
                    session,
                    human_id=payment.application.human_id,
                    popup_id=payment.application.popup_id,
                    sales_flow_id=payment.sales_flow_id
                    or payment.application.sales_flow_id,
                )
            elif not was_approved and payment.popup_id and payment.sales_flow_id:
                buyer_human_id = self._direct_buyer_human_id(session, payment)
                if buyer_human_id:
                    carts_crud.delete_by_human_popup(
                        session,
                        human_id=buyer_human_id,
                        popup_id=payment.popup_id,
                        sales_flow_id=payment.sales_flow_id,
                    )

            # Single atomic commit for the entire operation
            session.commit()
            session.refresh(payment)

        except HTTPException:
            session.rollback()
            raise
        except Exception:
            session.rollback()
            logger.exception("Failed to approve payment {}", payment_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to approve payment",
            )

        if not was_approved:
            # The row lock above determines the transition winner, including
            # callers that preloaded stale PENDING state before another approval.
            # Notify only after commit; tracking must never undo payment success.
            _schedule_committed_webhooks(session, payment)
            try:
                from app.services.purchase_events import schedule_purchase_events

                schedule_purchase_events(payment)
            except Exception:
                logger.exception(
                    "Failed to schedule Purchase notifications payment_id={}",
                    payment.id,
                )

        return payment

    @staticmethod
    def _record_amount_charged(
        payment: Payments, amount_charged: Decimal | None
    ) -> None:
        """Set ``amount_charged`` once from the provider-verified value.

        The first verified value wins: a later path that reads the same
        provider record (webhook after portal confirmation, or the reverse)
        only fills a missing value and never rewrites a recorded one.
        """
        if amount_charged is None:
            return
        if payment.amount_charged is None:
            payment.amount_charged = amount_charged
        elif payment.amount_charged != amount_charged:
            logger.warning(
                "Payment {} already records amount_charged={}; ignoring "
                "provider value {}",
                payment.id,
                payment.amount_charged,
                amount_charged,
            )

    @staticmethod
    def _fulfillment_error() -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Recipient could not be fulfilled",
        )

    @staticmethod
    def _invalid_transition(
        old_status: str, new_status: PaymentStatus
    ) -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "invalid_payment_transition",
                "message": (
                    f"Payment cannot transition from {old_status} to {new_status.value}"
                ),
            },
        )

    def _lock_attendee(
        self, session: Session, attendee_id: uuid.UUID
    ) -> Attendees | None:
        return session.exec(
            select(Attendees).where(Attendees.id == attendee_id).with_for_update()
        ).first()

    def _resolve_recipient_attendee(
        self,
        session: Session,
        payment: Payments,
        recipient: PaymentRecipients,
    ) -> Attendees:
        if (
            recipient.tenant_id != payment.tenant_id
            or recipient.payment_id != payment.id
        ):
            raise self._fulfillment_error()
        buyer_human_id = payment.buyer_human_id
        if (
            buyer_human_id is None
            or session.exec(
                select(Humans.id)
                .where(
                    Humans.id == buyer_human_id,
                    Humans.tenant_id == payment.tenant_id,
                )
                # Serialize the buyer without blocking FK key-share locks when
                # another buyer's recipient is linked to this same human.
                .with_for_update(key_share=True)
            ).first()
            is None
        ):
            raise self._fulfillment_error()
        buyer_application = None
        buyer_primary_category = None
        if recipient.human_id == buyer_human_id:
            from app.api.application.crud import applications_crud

            buyer_application = applications_crud.get_by_human_primary_flow(
                session, buyer_human_id, payment.popup_id
            )
            if buyer_application is not None:
                buyer_primary_category = session.exec(
                    select(AttendeeCategories).where(
                        AttendeeCategories.sales_flow_id
                        == buyer_application.sales_flow_id,
                        AttendeeCategories.tenant_id == payment.tenant_id,
                        AttendeeCategories.popup_id == payment.popup_id,
                        AttendeeCategories.is_primary.is_(True),  # type: ignore[union-attr]
                        AttendeeCategories.deleted_at.is_(None),  # type: ignore[union-attr]
                    )
                ).first()
        companion_category_id = None
        recipient_category_id = None
        if recipient.category_id is not None:
            category = session.exec(
                select(AttendeeCategories).where(
                    AttendeeCategories.id == recipient.category_id,
                    AttendeeCategories.tenant_id == payment.tenant_id,
                    AttendeeCategories.popup_id == payment.popup_id,
                    AttendeeCategories.deleted_at.is_(None),  # type: ignore[union-attr]
                )
            ).first()
            if category is not None and (
                payment.sales_flow_id is None
                or category.sales_flow_id == payment.sales_flow_id
            ):
                recipient_category_id = category.id
                if recipient.human_id is None and not category.is_primary:
                    companion_category_id = category.id

        if buyer_primary_category is None:
            from app.api.attendee_category.crud import attendee_categories_crud

            buyer_primary_category = attendee_categories_crud.get_primary_for_popup(
                session, payment.popup_id
            )
        buyer_primary_category_id = (
            buyer_primary_category.id if buyer_primary_category is not None else None
        )

        if (
            recipient.attendee_id is not None
            and recipient.existing_attendee_id is not None
            and recipient.attendee_id != recipient.existing_attendee_id
        ):
            raise self._fulfillment_error()
        requested_attendee_id = recipient.attendee_id or recipient.existing_attendee_id
        attendee = (
            self._lock_attendee(session, requested_attendee_id)
            if requested_attendee_id
            else None
        )
        if requested_attendee_id is not None and attendee is None:
            raise self._fulfillment_error()

        if recipient.human_id is not None:
            if (
                recipient.existing_attendee_id is not None
                or recipient.human_id != buyer_human_id
            ):
                raise self._fulfillment_error()
            human = session.exec(
                select(Humans)
                .where(
                    Humans.id == recipient.human_id,
                    Humans.tenant_id == payment.tenant_id,
                )
                .with_for_update()
            ).first()
            if human is None:
                raise self._fulfillment_error()
            if attendee is None:
                attendee_query = select(Attendees).where(
                    Attendees.tenant_id == payment.tenant_id,
                    Attendees.popup_id == payment.popup_id,
                    Attendees.human_id == recipient.human_id,
                )
                if buyer_application is not None:
                    attendee_query = attendee_query.where(
                        or_(
                            Attendees.application_id == buyer_application.id,
                            Attendees.application_id.is_(None),  # type: ignore[union-attr]
                        )
                    )
                attendee = session.exec(
                    attendee_query.order_by(Attendees.created_at, Attendees.id)
                    .limit(1)
                    .with_for_update()
                ).first()
            if attendee is not None and (
                attendee.tenant_id != payment.tenant_id
                or attendee.popup_id != payment.popup_id
                or attendee.human_id != recipient.human_id
                or (
                    buyer_application is not None
                    and attendee.application_id not in (None, buyer_application.id)
                )
            ):
                raise self._fulfillment_error()
            if buyer_application is not None and attendee is not None:
                if attendee.application_id is None:
                    attendee.application_id = buyer_application.id
                    attendee.category_id = buyer_primary_category_id
                    session.add(attendee)
                elif attendee.category_id is None and buyer_primary_category_id:
                    attendee.category_id = buyer_primary_category_id
                    session.add(attendee)
        elif attendee is not None:
            authorized = attendees_crud.get_for_human_popup(
                session,
                attendee_id=attendee.id,
                human_id=buyer_human_id,
                popup_id=payment.popup_id,
                tenant_id=payment.tenant_id,
            )
            if authorized is None:
                raise self._fulfillment_error()

        if attendee is not None and attendee.category_id is None:
            category_id = (
                companion_category_id
                or recipient_category_id
                or buyer_primary_category_id
            )
            if category_id is not None:
                attendee.category_id = category_id
                session.add(attendee)

        if attendee is None:
            from app.services.trial_limits import enforce_trial_attendee_cap

            enforce_trial_attendee_cap(session, payment.tenant_id)
            attendee = Attendees(
                tenant_id=payment.tenant_id,
                application_id=(
                    buyer_application.id if buyer_application is not None else None
                ),
                popup_id=payment.popup_id,
                human_id=recipient.human_id,
                managed_by_human_id=(
                    None if recipient.human_id is not None else buyer_human_id
                ),
                name=recipient.name,
                email=recipient.email,
                # Use the primary category for buyers when configured. A
                # previously approved payment still materializes without one.
                category_id=(
                    buyer_primary_category_id
                    if recipient.human_id == buyer_human_id
                    else companion_category_id
                    or recipient_category_id
                    or buyer_primary_category_id
                ),
                additional_data=recipient.profile_snapshot,
            )
            session.add(attendee)
            session.flush()

        # Resolve the recipient's identity, not the buyer's ownership. Explicit
        # recipient snapshots, manager and existing links remain unchanged.
        attendees_crud.link_pending_attendee_by_email(session, attendee)

        if recipient.attendee_id is None:
            recipient.attendee_id = attendee.id
            session.add(recipient)
        elif recipient.attendee_id != attendee.id:
            raise self._fulfillment_error()
        return attendee

    def _reconcile_payment_fulfillment(
        self,
        session: Session,
        payment: Payments,
        *,
        replace_access: bool = False,
    ) -> None:
        """Reconcile legacy personal fulfillment and classified product units."""
        if payment.payment_type == PaymentType.APPLICATION_FEE.value:
            return

        lines = list(
            session.exec(
                select(PaymentProducts)
                .where(PaymentProducts.payment_id == payment.id)
                .order_by(PaymentProducts.created_at, PaymentProducts.id)
                .with_for_update()
            ).all()
        )
        product_ids = {line.product_id for line in lines}
        products = list(
            session.exec(
                select(Products).where(
                    Products.id.in_(product_ids),  # type: ignore[attr-defined]
                    Products.tenant_id == payment.tenant_id,
                    Products.popup_id == payment.popup_id,
                )
            ).all()
        )
        products_by_id = {product.id: product for product in products}
        for line in lines:
            if (
                line.tenant_id != payment.tenant_id
                or line.quantity <= 0
                or line.product_id not in products_by_id
            ):
                raise self._fulfillment_error()

        classifications = {line.id: _classify_product_unit(line) for line in lines}
        personal_lines = [
            line for line in lines if classifications[line.id] == "attendee"
        ]
        ownerless_lines = [
            line for line in lines if classifications[line.id] == "ownerless"
        ]

        recipients = list(
            session.exec(
                select(PaymentRecipients)
                .where(PaymentRecipients.payment_id == payment.id)
                .order_by(PaymentRecipients.created_at, PaymentRecipients.id)
                .with_for_update()
            ).all()
        )
        recipients_by_id = {recipient.id: recipient for recipient in recipients}
        for recipient in recipients:
            if recipient.tenant_id != payment.tenant_id:
                raise self._fulfillment_error()
        referenced_recipient_ids = {
            line.payment_recipient_id
            for line in personal_lines
            if line.payment_recipient_id is not None
        }
        resolved_recipients: dict[uuid.UUID, Attendees] = {}
        for recipient_id in referenced_recipient_ids:
            recipient = recipients_by_id.get(recipient_id)
            if recipient is None:
                raise self._fulfillment_error()
            line = next(
                p for p in personal_lines if p.payment_recipient_id == recipient_id
            )
            try:
                self._resolve_unit_recipient(
                    session,
                    payment,
                    line,
                    products_by_id[line.product_id],
                    recipient,
                )
            except HTTPException as error:
                raise self._fulfillment_error() from error
            resolved_recipients[recipient_id] = self._resolve_recipient_attendee(
                session, payment, recipient
            )

        attendees_by_line: dict[uuid.UUID, Attendees] = {}
        for line in personal_lines:
            if line.payment_recipient_id:
                recipient = recipients_by_id.get(line.payment_recipient_id)
                attendee = resolved_recipients.get(line.payment_recipient_id)
                if recipient is None or attendee is None:
                    raise self._fulfillment_error()
                if line.attendee_id is None:
                    line.attendee_id = attendee.id
                    session.add(line)
                elif line.attendee_id is not None and line.attendee_id != attendee.id:
                    raise self._fulfillment_error()
            elif line.attendee_id is None:
                raise self._fulfillment_error()
            else:
                attendee = self._lock_attendee(session, line.attendee_id)
                if attendee is None or (
                    attendee.tenant_id != payment.tenant_id
                    or attendee.popup_id != payment.popup_id
                ):
                    raise self._fulfillment_error()
            attendees_by_line[line.id] = attendee

        line_ids = [line.id for line in personal_lines + ownerless_lines]
        if replace_access:
            self._replace_access_holdings(
                session,
                payment.id,
                {line.id for line in lines},
                {attendee.id for attendee in attendees_by_line.values()},
            )

        tickets = (
            list(
                session.exec(
                    select(AttendeeProducts)
                    .where(
                        or_(
                            AttendeeProducts.payment_id == payment.id,
                            AttendeeProducts.payment_product_id.in_(line_ids),  # type: ignore[attr-defined]
                        )
                    )
                    .order_by(AttendeeProducts.id)
                    .with_for_update()
                    .execution_options(populate_existing=True)
                ).all()
            )
            if line_ids
            else []
        )
        by_lineage = {
            (ticket.payment_product_id, ticket.unit_index): ticket
            for ticket in tickets
            if ticket.payment_product_id in line_ids
        }
        unlinked: dict[tuple[uuid.UUID, uuid.UUID], list[AttendeeProducts]] = {}
        for ticket in tickets:
            if ticket.payment_product_id is None:
                unlinked.setdefault((ticket.attendee_id, ticket.product_id), []).append(
                    ticket
                )

        expected_lineage: set[tuple[uuid.UUID, int]] = set()
        for line in personal_lines:
            attendee_id = attendees_by_line[line.id].id
            candidates = unlinked.get((attendee_id, line.product_id), [])
            for unit_index in range(line.quantity):
                key = (line.id, unit_index)
                expected_lineage.add(key)
                ticket = by_lineage.get(key) or (
                    candidates.pop(0) if candidates else None
                )
                # An old approval replay must not resurrect a replaced pass
                # whose inventory is already available to another buyer.
                if ticket is not None and ticket.stock_released_at is not None:
                    continue
                if ticket is None:
                    ticket = AttendeeProducts(
                        tenant_id=payment.tenant_id,
                        attendee_id=attendee_id,
                        product_id=line.product_id,
                        check_in_code=generate_check_in_code(""),
                    )
                    session.add(ticket)
                ticket.attendee_id = attendee_id
                ticket.product_id = line.product_id
                ticket.payment_id = payment.id
                ticket.payment_product_id = line.id
                ticket.unit_index = unit_index
                ticket.revoked_at = None
                ticket.product_category_snapshot = line.product_category
                ticket.requires_check_in_snapshot = line.requires_check_in_snapshot
                if ticket.purchase_metadata is None:
                    ticket.purchase_metadata = line.purchase_metadata
                session.add(ticket)

        for line in ownerless_lines:
            for unit_index in range(line.quantity):
                key = (line.id, unit_index)
                expected_lineage.add(key)
                ticket = by_lineage.get(key)
                if ticket is None:
                    ticket = AttendeeProducts(
                        tenant_id=payment.tenant_id,
                        attendee_id=None,
                        product_id=line.product_id,
                        check_in_code=generate_check_in_code(""),
                    )
                    session.add(ticket)
                ticket.attendee_id = None
                ticket.product_id = line.product_id
                ticket.payment_id = payment.id
                ticket.payment_product_id = line.id
                ticket.unit_index = unit_index
                ticket.revoked_at = None
                ticket.product_category_snapshot = line.product_category
                ticket.requires_check_in_snapshot = line.requires_check_in_snapshot
                if ticket.purchase_metadata is None:
                    ticket.purchase_metadata = line.purchase_metadata
                session.add(ticket)

        unexpected: list[AttendeeProducts] = []
        for ticket in tickets:
            lineage = (ticket.payment_product_id, ticket.unit_index)
            if (
                ticket.payment_product_id in line_ids
                and lineage not in expected_lineage
            ):
                unexpected.append(ticket)
        for candidates in unlinked.values():
            unexpected.extend(candidates)
        revoked_at = datetime.now(UTC)
        for ticket in unexpected:
            if ticket.revoked_at is None:
                ticket.revoked_at = revoked_at
                session.add(ticket)

        accommodation_payments.confirm_for_payment(session, payment.id)
        accommodation_payments.link_payment_product_attendees(session, payment.id)
        session.flush()

    def _replace_access_holdings(
        self,
        session: Session,
        payment_id: uuid.UUID,
        payment_line_ids: set[uuid.UUID],
        attendee_ids: set[uuid.UUID],
    ) -> None:
        """Revoke prior access and release inventory once, in this transaction."""
        from app.api.product.crud import products_crud

        if not attendee_ids:
            return

        statement = (
            select(AttendeeProducts)
            .join(Products, Products.id == AttendeeProducts.product_id)
            .where(
                AttendeeProducts.attendee_id.in_(attendee_ids),  # type: ignore[attr-defined]
                AttendeeProducts.product_category_snapshot == "ticket",
                AttendeeProducts.revoked_at.is_(None),  # type: ignore[union-attr]
                or_(
                    AttendeeProducts.payment_id.is_(None),  # type: ignore[union-attr]
                    AttendeeProducts.payment_id != payment_id,
                ),
                or_(
                    AttendeeProducts.payment_product_id.is_(None),  # type: ignore[union-attr]
                    AttendeeProducts.payment_product_id.not_in(payment_line_ids),  # type: ignore[union-attr]
                ),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        holdings = list(session.exec(statement).all())
        revoked_at = datetime.now(UTC)
        for holding in holdings:
            if holding.stock_released_at is None:
                products_crud.restore_total_stock(session, holding.product_id, 1)
                holding.stock_released_at = revoked_at
            holding.revoked_at = revoked_at
            session.add(holding)

        session.flush()
        logger.info(
            "Revoked {} replaced access holdings for {} attendees",
            len(holdings),
            len(attendee_ids),
        )

    def _remove_products_from_attendees(
        self,
        session: Session,
        payment: Payments,
    ) -> None:
        """Revoke active units linked to this payment without deleting history."""
        locked_payment = self._lock_payment(session, payment.id)
        if locked_payment is None:
            return
        logger.info("Revoking product units for payment {}", payment.id)
        tickets = list(
            session.exec(
                select(AttendeeProducts)
                .where(
                    AttendeeProducts.payment_id == payment.id,
                    AttendeeProducts.revoked_at.is_(None),  # type: ignore[union-attr]
                )
                .with_for_update()
            ).all()
        )
        revoked_at = datetime.now(UTC)
        for ticket in tickets:
            ticket.revoked_at = revoked_at
            session.add(ticket)

        session.flush()

    @staticmethod
    def _lock_payment(session: Session, payment_id: uuid.UUID) -> Payments | None:
        """Lock and refresh one Payment as the lifecycle transition marker."""
        return session.exec(
            select(Payments)
            .where(Payments.id == payment_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()

    def _restore_payment_stock(
        self,
        session: Session,
        payment: Payments,
    ) -> None:
        """Restore total_stock_remaining and shared_stock_remaining for every
        product/tier in the payment.

        Source of truth for per-product quantities is the immutable
        PaymentProducts rows keyed by payment_id. SimpleFI's webhook payload
        carries only the external payment_request.id, so the local snapshot is
        queried after locking the Payment.

        Locks the Payment and restores only while it still holds stock. The
        terminal status is the compare-and-set marker that makes replay and
        concurrent cancellation exact-once; Product caps remain a backstop.
        """
        from app.api.product.crud import products_crud

        locked_payment = self._lock_payment(session, payment.id)
        if locked_payment is None or locked_payment.status in {
            PaymentStatus.CANCELLED.value,
            PaymentStatus.EXPIRED.value,
            PaymentStatus.REJECTED.value,
        }:
            return

        # Free the rooms this payment was holding. Runs before the early return
        # below: a cart of nothing but accommodation has no product snapshot to
        # restore, and its rooms would stay locked until the hold expiry.
        # Confirmed bookings are left alone — a refund is a separate decision.
        accommodation_payments.release_for_payment(session, locked_payment.id)

        if not locked_payment.products_snapshot:
            return

        products = session.exec(
            select(PaymentProducts).where(
                PaymentProducts.payment_id == locked_payment.id
            )
        ).all()
        # Revocation alone is not evidence of a return: pre-migration swaps
        # revoked passes without restoring inventory. Only subtract explicitly
        # released units, retaining snapshot quantities for missing unit rows.
        released = session.exec(
            select(AttendeeProducts).where(
                AttendeeProducts.payment_id == locked_payment.id,
                AttendeeProducts.stock_released_at.is_not(None),
            )
        ).all()
        released_by_line = Counter(
            unit.payment_product_id
            for unit in released
            if unit.payment_product_id is not None
        )
        # Legacy units can carry payment_id without payment_product_id. Allocate
        # their returns across matching snapshot lines only once.
        legacy_returns = Counter(
            unit.product_id for unit in released if unit.payment_product_id is None
        )
        for pp in products:
            remaining = max(0, pp.quantity - released_by_line[pp.id])
            legacy_returned = min(remaining, legacy_returns[pp.product_id])
            legacy_returns[pp.product_id] -= legacy_returned
            remaining -= legacy_returned
            # Restore per-product total stock counter (no-op for unlimited products).
            if remaining:
                products_crud.restore_total_stock(session, pp.product_id, remaining)

    # ------------------------------------------------------------------
    # ADR-2 / ADR-3 / ADR-4  — supersede helpers
    # ------------------------------------------------------------------

    def _reconcile_approved(
        self,
        session: Session,
        payment: Payments,
        *,
        amount_charged: Decimal | None = None,
    ) -> Payments:
        """Idempotently approve a payment whose SimpleFi status is already approved.

        Called by supersede_pending_payments (race-lost path) and the pending
        payment sweeper (approved-during-sweep path).  Confirmation email
        dispatch is the caller's responsibility because this method is
        synchronous.

        Acquires a ``SELECT ... FOR UPDATE`` row lock before reconciling through
        approve_payment. Fulfillment lineage, rather than status alone, makes an
        already-approved replay safe and repairs missing ticket units.

        Returns the (possibly freshly) approved payment.
        """
        # Lock the row and refresh stale state loaded by supersede/sweeper paths.
        fresh = session.exec(
            select(Payments).where(Payments.id == payment.id).with_for_update()
        ).first()
        if fresh is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payment not found",
            )
        if fresh.payment_type == PaymentType.APPLICATION_FEE.value:
            # Fees have no tickets; their approval moves the application out of
            # PENDING_FEE. The status email is sent by async callers only.
            from app.api.payment.fee_approval import apply_fee_approval

            return apply_fee_approval(
                session, payment.id, amount_charged=amount_charged
            ).payment
        return self.approve_payment(session, payment.id, amount_charged=amount_charged)

    def _find_pending_by_application(
        self, session: Session, application_id: uuid.UUID
    ) -> Payments | None:
        """Pending provider checkout managed by supersede and its race guard."""
        return session.exec(
            select(Payments).where(
                Payments.application_id == application_id,
                Payments.status == PaymentStatus.PENDING.value,
                Payments.source == PaymentSource.SIMPLEFI.value,
                Payments.external_id.is_not(None),  # type: ignore[union-attr]
            )
        ).first()

    def _check_no_pending_sibling_by_application(
        self,
        session: Session,
        application_id: uuid.UUID,
    ) -> None:
        """Post-lock guard (authenticated): abort when a concurrent sibling PENDING payment exists.

        Called AFTER the ``applications FOR UPDATE`` lock is acquired in
        create_payment. A sibling is a PENDING provider checkout linked to
        this application_id — meaning a concurrent create_payment call already
        passed the supersede pre-step and started a new payment.  The slower
        caller should abort so there is exactly ONE new PENDING payment per
        application.

        Raises HTTP 409 ``concurrent_payment_in_progress``.  NO SimpleFi call
        is made under this lock (ADR-2 invariant).
        """
        # Match supersede's scope. Imported/manual payments cannot be cancelled
        # by this checkout and must not be mistaken for a concurrent request.
        sibling = self._find_pending_by_application(session, application_id)
        if sibling is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "concurrent_payment_in_progress",
                    "message": (
                        "Another payment for this application is currently being "
                        "processed. Please wait a moment and try again."
                    ),
                },
            )

    def _find_pending_by_email_popup(
        self,
        session: Session,
        email: str,
        popup_id: uuid.UUID,
        sales_flow_id: uuid.UUID | None = None,
    ) -> Payments | None:
        """Return the first PENDING SimpleFi open-checkout payment for email+popup, or None.

        Used by the continuity-proof gate to check whether a prior PENDING
        payment exists without triggering any SimpleFi calls.  Same query as
        supersede_pending_payments (email path) so they stay in sync.
        """
        statement = (
            select(Payments)
            .where(
                Payments.popup_id == popup_id,
                Payments.status == PaymentStatus.PENDING.value,  # type: ignore[arg-type]
                Payments.application_id.is_(None),  # type: ignore[union-attr]
                Payments.source == PaymentSource.SIMPLEFI.value,  # type: ignore[arg-type]
                Payments.external_id.is_not(None),  # type: ignore[union-attr]
            )
            .where(text("buyer_snapshot->>'buyer_email' = :email"))
            .params(email=email.lower())
        )
        if sales_flow_id is not None:
            statement = statement.where(Payments.sales_flow_id == sales_flow_id)
        return session.exec(statement).first()

    def _validate_cart_continuity_proof(
        self,
        session: Session,
        popup: "Popups",
        buyer_email: str,
        cid: uuid.UUID | None,
        sig: str | None,
        sales_flow_id: uuid.UUID | None = None,
    ) -> bool:
        """Return True iff cid+sig constitute a valid cart continuity proof for this buyer+popup.

        Reuses verify_cart_restore_token from checkout_signing — the same HMAC
        scheme used by GET /checkout/{slug}/cart?cid=&sig= (cart restore).
        A valid proof requires ALL of:
        1. Both cid and sig are present.
        2. The popup has an open_checkout_signing_secret.
        3. HMAC signature is valid for the given cid and secret.
        4. The referenced cart belongs to this popup (popup_id match built into
           carts_crud.find_by_id_popup).
        5. The cart's email matches the buyer email (case-insensitive).

        A valid token for a different email or a different popup is always invalid.

        The secret is read from the popup on purpose, unlike the open-checkout
        landing redirect, which now reads the flow's. A cart is popup-scoped and
        its restore link is issued before any flow is resolved, so a per-flow
        secret would have nothing to verify against. The popup's is
        auto-provisioned at creation and never surfaced as a setting.
        """
        if cid is None or sig is None:
            return False
        secret = popup.open_checkout_signing_secret
        if not secret:
            return False
        from app.api.cart.crud import carts_crud as _carts_crud  # noqa: PLC0415

        cart = _carts_crud.find_by_id_popup(session, cid, popup.id, sales_flow_id)
        legacy_proof = False
        if cart is None and sales_flow_id is not None:
            candidate = _carts_crud.find_by_id_popup(session, cid, popup.id)
            from app.api.sales_flow.crud import sales_flows_crud  # noqa: PLC0415

            default = sales_flows_crud.get_default_flow(session, popup.id)
            if (
                candidate is not None
                and candidate.sales_flow_id is None
                and default is not None
                and default.id == sales_flow_id
            ):
                cart = candidate
                legacy_proof = True
        if cart is None:
            return False
        cart_flow_id = cart.sales_flow_id
        valid = verify_cart_restore_token(
            str(cid),
            sig,
            secret,
            popup_id=str(popup.id),
            flow_id=str(cart_flow_id or ""),
        ) or (legacy_proof and verify_cart_restore_token(str(cid), sig, secret))
        if not valid:
            return False
        cart_email: str = getattr(cart, "email", None) or ""
        return cart_email.lower() == buyer_email.lower()

    def _check_no_pending_sibling_by_email_popup(
        self,
        session: Session,
        email: str,
        popup_id: uuid.UUID,
    ) -> None:
        """Post-lock guard (open checkout): abort when a concurrent sibling PENDING payment exists.

        Called inside the ``pg_try_advisory_lock`` section in
        create_open_ticketing_payment.  Matches PENDING open-checkout payments
        by the ``buyer_snapshot->>'buyer_email'`` JSONB field (stored as
        lowercase at creation time).

        Raises HTTP 409 ``concurrent_payment_in_progress``.  NO SimpleFi call
        is made under this lock (ADR-2 invariant).
        """
        sibling = self._find_pending_by_email_popup(session, email, popup_id)
        if sibling is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "concurrent_payment_in_progress",
                    "message": (
                        "Another checkout is currently in progress for this email. "
                        "Please wait a moment and try again."
                    ),
                },
            )

    def get_stale_pending_payments(
        self,
        session: Session,
        threshold_minutes: int,
        batch_size: int,
    ) -> list["Payments"]:
        """Return PENDING SimpleFi payments older than ``threshold_minutes``.

        A payment is SimpleFi-backed when it carries a provider id
        (``external_id``) and either a provider source or, for payments that
        predate ``source``, the SimpleFi checkout URL it was created with.
        Plan activation rewrites ``source`` to the plan's rail (Crypto, Stripe,
        MercadoPago) while the payment is still pending, so those count too.
        Rows without ``checkout_url`` and without a source (seeded or imported
        data) are left alone: nothing ties them to a SimpleFi resource.

        Query consumes the ``ix_payments_pending_queue`` partial index
        (``WHERE status = 'pending'``) so the full payments table is never
        scanned.  Results are ordered by ``created_at`` (oldest first) so
        each batch makes progress and the same rows are not repeatedly skipped.

        Used by the pending-payment sweeper (ADR-5).
        """
        threshold = datetime.now(UTC) - timedelta(minutes=threshold_minutes)
        return list(
            session.exec(
                select(Payments)
                .where(
                    Payments.status == PaymentStatus.PENDING.value,  # type: ignore[arg-type]
                    Payments.external_id.is_not(None),  # type: ignore[union-attr]
                    or_(
                        Payments.source.in_(  # type: ignore[union-attr]
                            [source.value for source in PaymentSource]
                        ),
                        and_(
                            Payments.source.is_(None),  # type: ignore[union-attr]
                            Payments.checkout_url.is_not(None),  # type: ignore[union-attr]
                        ),
                    ),
                    Payments.created_at < threshold,
                )
                .order_by(Payments.created_at)
                .limit(batch_size)
            ).all()
        )

    def supersede_pending_payments(
        self,
        session: Session,
        *,
        application_id: uuid.UUID | None = None,
        email: str | None = None,
        popup_id: uuid.UUID | None = None,
        locale: str | None = None,
        return_context: str = "direct",
    ) -> None:
        """Cancel any prior PENDING SimpleFi payment for this buyer before creating a new one.

        ADR-2: Runs as a committed PRE-STEP at the START of create_payment
        (authenticated) and create_open_ticketing_payment (open checkout),
        BEFORE any DB lock is acquired and BEFORE stock/coupon reservation.
        The SimpleFi cancel HTTP call MUST NOT be made while holding any DB
        lock.

        Lookup key:
        - Authenticated: ``application_id`` — finds PENDING payment with
          matching application_id, source=SIMPLEFI, external_id IS NOT NULL.
        - Open checkout: ``email + popup_id`` — finds PENDING open-checkout
          payment with matching ``buyer_snapshot->>'buyer_email'`` and popup_id.

        Outcomes:
        - CANCELED: calls ``update_status(old, CANCELLED)`` which COMMITs the
          release of coupon, stock, and credit holds.  Returns normally.
        - ALREADY_APPROVED: calls ``_reconcile_approved`` (idempotent approve),
          then raises HTTP 409 ``previous_payment_completed``. The detail body
          carries no payment identifiers; open checkout uses a signed external
          redirect when configured, or a generic internal page for an explicit
          portal return context with no external destination.
        - Any exception (CancelOutcomeAmbiguousError, transport, 5xx): raises
          HTTP 502 ``payment_cancel_failed``.  Holds are NOT released — never
          release without SimpleFi confirmation.

        If no prior PENDING payment exists, this method is a no-op.

        Args:
            session: Active DB session.  update_status commits on CANCELED path.
            application_id: Lookup key for authenticated checkout.
            email: Buyer email for open-checkout lookup (requires popup_id).
            popup_id: Required when email is provided.
            locale: Checkout language of the new purchase attempt, forwarded
                to the resolved 409 redirect. Falls back to the popup default.
            return_context: Explicit direct or portal origin for safe fallback.
        """

        # Locate the prior PENDING SimpleFi payment for this buyer
        prior: Payments | None = None

        if application_id is not None:
            prior = self._find_pending_by_application(session, application_id)
        elif email is not None and popup_id is not None:
            prior = self._find_pending_by_email_popup(session, email, popup_id)

        if prior is None:
            return  # No prior pending payment — nothing to supersede

        self._supersede_located_pending(
            session,
            prior,
            anonymous=(application_id is None),
            locale=locale,
            return_context=return_context,
        )

    def _supersede_located_pending(
        self,
        session: Session,
        prior: "Payments",
        *,
        anonymous: bool,
        locale: str | None = None,
        return_context: str = "direct",
    ) -> None:
        """Cancel an already-located PENDING SimpleFi payment and release its holds.

        This is the shared release core called by both:
        - ``supersede_pending_payments`` (create-time backstop, locate+delegate),
        - ``release_pending_open`` / ``release_pending_authenticated`` (return-time).

        The caller is responsible for:
        1. Locating ``prior`` (the PENDING payment object).
        2. Validating any ownership/proof before calling this method.
        3. Acquiring any advisory lock needed for the open-checkout path
           (return-time callers must hold ``pg_try_advisory_xact_lock`` around
           this call when the anonymous path is used; create-time callers
           already do so in ``create_open_ticketing_payment``).

        Outcomes (identical to the original ``supersede_pending_payments`` logic):
        - CANCELED: ``update_status(CANCELLED)`` commits hold release. Returns normally.
        - ALREADY_APPROVED: ``_reconcile_approved`` + raises HTTP 409
          ``previous_payment_completed``. The 409 detail carries:
          - ``anonymous=True``: signed-or-omitted redirect_url, NO payment_id.
          - ``anonymous=False``: passes-page redirect, NO payment_id.
        - Any exception (CancelOutcomeAmbiguousError, transport, 5xx): raises
          HTTP 502 ``payment_cancel_failed``. Holds are NOT released.

        ADR invariants:
        - ALL releases go through ``update_status`` (ADR-1 row lock).
        - SimpleFi cancel is called OUTSIDE any DB lock (ADR-2, ADR-3).

        Args:
            session: Active DB session.
            prior: The located PENDING payment.  Must be a SIMPLEFI PENDING payment
                   with a non-NULL external_id (caller's responsibility to verify).
            anonymous: True for the open-checkout path (no application_id);
                       False for the authenticated path.  Controls how the
                       ALREADY_APPROVED redirect URL is constructed.
        """
        from app.api.popup.models import Popups as _Popups
        from app.api.sales_flow.models import SalesFlows as _SalesFlows
        from app.api.sales_flow.resolver import build_effective_config
        from app.api.tenant.models import Tenants as _Tenants
        from app.api.tenant.utils import get_portal_url
        from app.services.simplefi import get_simplefi_client
        from app.services.simplefi.client import (
            CancelOutcome,
            CancelOutcomeAmbiguousError,
        )

        # Resolve the flow override first, then inherit the popup key.
        _popup = session.get(_Popups, prior.popup_id)
        _flow = (
            session.get(_SalesFlows, prior.sales_flow_id)
            if prior.sales_flow_id
            else None
        )
        simplefi_api_key = (_flow.simplefi_api_key if _flow else None) or (
            _popup.simplefi_api_key if _popup else None
        )
        if _popup is None or not simplefi_api_key:
            # No API key: the payment was never sent to SimpleFi (orphaned).
            # Release holds anyway since there is no live link to protect.
            logger.warning(
                "_supersede_located_pending: no simplefi_api_key for popup={}, "
                "releasing holds on orphaned payment={}",
                prior.popup_id,
                prior.id,
            )
            self.update_status(session, prior.id, PaymentStatus.CANCELLED)
            return

        simplefi_client = get_simplefi_client(simplefi_api_key)

        # Call SimpleFi cancel OUTSIDE any DB lock (ADR-2, ADR-3)
        try:
            if is_simplefi_plan(prior):
                outcome = simplefi_client.cancel_installment_plan(
                    str(prior.external_id)
                )
            else:
                outcome = simplefi_client.cancel_payment_request(str(prior.external_id))
        except CancelOutcomeAmbiguousError as exc:
            # Outcome unresolvable (ambiguous response from SimpleFi) — do NOT
            # release holds.  Distinct log from transport failures so alerts
            # can differentiate provider-side ambiguity from network issues.
            logger.warning(
                "_supersede_located_pending: SimpleFi cancel outcome ambiguous "
                "payment={}, error={!r}",
                prior.id,
                exc,
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "payment_cancel_failed",
                    "message": "We could not process your payment. Please try again.",
                },
            ) from exc
        except Exception as exc:
            # Transport error, timeout, or 5xx — do NOT release holds
            logger.warning(
                "_supersede_located_pending: SimpleFi cancel failed "
                "payment={}, error={!r}",
                prior.id,
                exc,
            )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail={
                    "code": "payment_cancel_failed",
                    "message": "We could not process your payment. Please try again.",
                },
            ) from exc

        if outcome == CancelOutcome.CANCELED:
            # Happy path: cancel confirmed — commit the hold release
            self.update_status(session, prior.id, PaymentStatus.CANCELLED)

        elif outcome == CancelOutcome.ALREADY_APPROVED:
            # Race lost: prior payment completed concurrently.
            # Idempotently approve to ensure tickets are issued.
            self._reconcile_approved(session, prior)

            # Build a safe redirect URL for the 409 response.
            # Security contract (S1):
            #   - Never expose the raw payment UUID to anonymous callers.
            #   - Open checkout: return a SIGNED external redirect when both a
            #     signing secret and external success URL are configured.
            #     An explicit portal request with no external destination may
            #     use the generic portal completion page because it carries no
            #     payment UUID. Direct checkout otherwise remains message-only.
            #   - Authenticated: redirect to the buyer's own passes page; no
            #     payment UUID is needed or included.
            redirect_url: str | None = None
            _tenant = session.get(_Tenants, prior.tenant_id) if _popup else None

            if anonymous and _popup is not None and _tenant is not None:
                # Open-checkout path: signed external redirect only.
                # The landing page belongs to the flow this payment was made
                # through — the same one that answered on the way in, read
                # back off the payment's own provenance column.
                #
                # A payment predating that column names no flow. It still went
                # through one, so the popup's default answers for it rather
                # than the buyer losing a redirect that worked when they paid.
                _flow = (
                    session.get(_SalesFlows, prior.sales_flow_id)
                    if prior.sales_flow_id
                    else None
                )
                if _flow is None:
                    from app.api.sales_flow.crud import (  # noqa: PLC0415
                        sales_flows_crud as _flows_crud,
                    )

                    _flow = _flows_crud.get_default_flow(session, prior.popup_id)
                _config = build_effective_config(_flow) if _flow is not None else None
                secret = _config.open_checkout_signing_secret if _config else None
                if secret and _config and _config.open_checkout_success_url:
                    _now = datetime.now(UTC)
                    payload = build_thank_you_payload(
                        order_id=str(prior.id),
                        first_name=str(
                            (prior.buyer_snapshot or {}).get("first_name", "")
                        ),
                        email=str((prior.buyer_snapshot or {}).get("buyer_email", "")),
                        items=[
                            {
                                "title": pp.product_name,
                                "qty": pp.quantity,
                                "price": float(
                                    pp.effective_unit_price
                                    if pp.effective_unit_price is not None
                                    else pp.product_price
                                ),
                            }
                            for pp in prior.products_snapshot
                        ],
                        amount_total=float(prior.amount),
                        currency=prior.currency or "",
                        issued_at=_now.isoformat(),
                        exp=int(_now.timestamp()) + 30 * 60,
                    )
                    lang = locale or _popup.default_language or "en"
                    success_base = _config.open_checkout_success_url.replace(
                        "{locale}", lang
                    )
                    success_base = append_query_params(success_base, [("lang", lang)])
                    redirect_url = build_signed_redirect_url(
                        success_base, payload, secret
                    )
                # When a portal checkout has no resolved external destination,
                # the request-level context can safely return a generic internal
                # completion page without exposing the payment id.
                if (
                    redirect_url is None
                    and return_context == "portal"
                    and not (_config and _config.open_checkout_success_url)
                ):
                    portal_base = get_portal_url(_tenant)
                    lang = locale or _popup.default_language or "en"
                    redirect_url = append_query_params(
                        f"{portal_base}/portal/{_popup.slug}/thank-you",
                        [("lang", lang), ("flow", _flow.slug)],
                    )

            elif not anonymous and _popup is not None and _tenant is not None:
                # Authenticated path: send buyer to their own passes page.
                portal_base = get_portal_url(_tenant)
                redirect_url = f"{portal_base}/portal/{_popup.slug}/passes"

            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={
                    "code": "previous_payment_completed",
                    "message": "Your previous payment was completed.",
                    "redirect_url": redirect_url,
                },
            )

    def release_pending_open(
        self,
        session: Session,
        *,
        popup: "Popups",
        sales_flow_id: uuid.UUID | None = None,
        email: str,
        cid: uuid.UUID | None,
        sig: str | None,
    ) -> "ReleaseResult":
        """Release a PENDING payment for an anonymous open-checkout buyer on return.

        Return-time entry point for the anonymous (cid/sig) proof surface.
        Validates the cart continuity proof before any release attempt; on
        invalid/missing proof returns released=False without any SimpleFi call
        (enumeration-safe — no signal about PENDING existence).

        Feature-flag guard: if SUPERSEDE_PENDING_ENABLED is False, returns
        released=False immediately with no SimpleFi call.

        ADR-R3: All False outcomes produce identical response bodies (no oracle).
        ADR-R1: The advisory lock is transaction-scoped; acquired here around
                _supersede_located_pending to protect against concurrent returns.

        Args:
            session: Active DB session.
            popup: The resolved popup (required for secret lookup + lock key).
            email: Buyer email (used as the payment lookup key).
            cid: Cart ID from the cart restore token.
            sig: HMAC signature from the cart restore token.

        Returns:
            ReleaseResult(released=True) if a PENDING payment was cancelled.
            ReleaseResult(released=False) otherwise (proof invalid, no PENDING, flag off).

        Raises:
            HTTPException 409: ALREADY_APPROVED race (reuses ADR-4 contract).
            HTTPException 502: SimpleFi transport failure.
        """
        from app.core.config import settings as _settings

        if not _settings.SUPERSEDE_PENDING_ENABLED:
            return ReleaseResult(released=False)

        # Validate proof BEFORE any DB read that could leak payment existence.
        # Invalid/missing proof → immediate no-op (enumeration-safe).
        if not self._validate_cart_continuity_proof(
            session, popup, email, cid, sig, sales_flow_id
        ):
            return ReleaseResult(released=False)

        # Locate PENDING payment for this email+popup.
        prior = self._find_pending_by_email_popup(
            session, email, popup.id, sales_flow_id
        )
        if prior is None:
            return ReleaseResult(released=False)

        # Acquire transaction-scoped advisory lock keyed by (popup_id, email).
        # pg_try_advisory_xact_lock returns False if another caller already holds
        # the lock for this email — we yield to them and return released=False.
        # This protects against concurrent return-release callers on the same
        # email.  The FOR UPDATE inside update_status remains the final serializer
        # (ADR-1) and handles any concurrent callers that don't acquire this lock
        # (e.g. the sweeper or webhook path).
        from sqlalchemy import text as _text

        got_lock = session.exec(
            _text(
                "SELECT pg_try_advisory_xact_lock(hashtext(:key)::bigint)"
            ).bindparams(key=f"{popup.id}:{email.lower()}")
        ).scalar()

        if not got_lock:
            # Another concurrent return-release is in progress for this email.
            # Yield to them; update_status's FOR UPDATE ensures exactly-once release.
            return ReleaseResult(released=False)

        # Re-locate after lock: a concurrent caller may have cancelled it already.
        prior = self._find_pending_by_email_popup(
            session, email, popup.id, sales_flow_id
        )
        if prior is None:
            return ReleaseResult(released=False)

        self._supersede_located_pending(session, prior, anonymous=True)
        return ReleaseResult(released=True)

    def release_pending_authenticated(
        self,
        session: Session,
        *,
        application_id: uuid.UUID,
        human_id: uuid.UUID,
    ) -> "ReleaseResult":
        """Release a PENDING payment for an authenticated buyer on return.

        Return-time entry point for the authenticated (application_id) proof
        surface.  Verifies the application belongs to human_id before any
        release attempt (ownership check mirrors create_my_payment at router.py:796).

        Feature-flag guard: if SUPERSEDE_PENDING_ENABLED is False, returns
        released=False immediately.

        Args:
            session: Active DB session.
            application_id: The application whose PENDING payment to release.
            human_id: The current human's ID (from auth token).

        Returns:
            ReleaseResult(released=True) if a PENDING payment was cancelled.
            ReleaseResult(released=False) if no PENDING exists or flag is off.

        Raises:
            HTTPException 404: application not found or not owned by human_id.
            HTTPException 409: ALREADY_APPROVED race (reuses ADR-4 contract).
            HTTPException 502: SimpleFi transport failure.
        """
        from app.api.application.crud import applications_crud
        from app.core.config import settings as _settings

        if not _settings.SUPERSEDE_PENDING_ENABLED:
            return ReleaseResult(released=False)

        # Verify ownership (mirrors create_my_payment ownership check).
        application = applications_crud.get(session, application_id)
        if not application or application.human_id != human_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Application not found",
            )

        # Locate PENDING payment for this application.
        prior = session.exec(
            select(Payments).where(
                Payments.application_id == application_id,
                Payments.status == PaymentStatus.PENDING.value,  # type: ignore[arg-type]
                Payments.source == PaymentSource.SIMPLEFI.value,  # type: ignore[arg-type]
                Payments.external_id.is_not(None),  # type: ignore[union-attr]
            )
        ).first()

        if prior is None:
            return ReleaseResult(released=False)

        self._supersede_located_pending(session, prior, anonymous=False)
        return ReleaseResult(released=True)

    def update_status(
        self,
        session: Session,
        payment_id: uuid.UUID,
        new_status: PaymentStatus,
    ) -> Payments:
        """Update payment status.

        ADR-1: A ``SELECT ... FOR UPDATE`` row lock is acquired at the top of
        this method to serialize concurrent callers (supersede, SimpleFi
        webhook, sweeper).  The PENDING-only release guard below is therefore
        atomic: only one caller reads PENDING and releases holds; subsequent
        callers find the status already terminal and skip the release.
        """
        # ADR-1: Acquire row lock AND read fresh state in a single query.
        # Using ``with_for_update()`` on the SELECT bypasses the session
        # identity map, ensuring this caller sees the post-lock DB state
        # even when the same session pre-loaded the payment as PENDING
        # (e.g. supersede loads ``prior`` before calling update_status; a
        # concurrent transaction could commit CANCELLED between those two
        # points; the old two-step approach — raw text() lock + self.get() —
        # would return the stale PENDING from the identity map and release
        # holds a second time).
        payment = self._lock_payment(session, payment_id)
        if not payment:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Payment not found",
            )

        old_status = payment.status
        if old_status == new_status.value and new_status != PaymentStatus.APPROVED:
            session.commit()
            session.refresh(payment)
            return payment
        terminal_statuses = {
            PaymentStatus.CANCELLED.value,
            PaymentStatus.EXPIRED.value,
            PaymentStatus.REJECTED.value,
        }
        if old_status in terminal_statuses and new_status.value in terminal_statuses:
            session.commit()
            session.refresh(payment)
            return payment
        valid_transition = old_status == PaymentStatus.PENDING.value or (
            old_status == PaymentStatus.APPROVED.value
            and new_status == PaymentStatus.CANCELLED
        )
        if not valid_transition and not (
            old_status == PaymentStatus.APPROVED.value
            and new_status == PaymentStatus.APPROVED
        ):
            error = self._invalid_transition(old_status, new_status)
            session.rollback()
            raise error

        leaving_stock_holding_status = new_status in (
            PaymentStatus.CANCELLED,
            PaymentStatus.REJECTED,
            PaymentStatus.EXPIRED,
        ) and old_status in {PaymentStatus.PENDING.value, PaymentStatus.APPROVED.value}
        if leaving_stock_holding_status:
            self._remove_products_from_attendees(session, payment)
            self._restore_payment_stock(session, payment)
        if leaving_stock_holding_status and old_status == PaymentStatus.PENDING.value:
            # Release the coupon use held since payment creation. Same guard as
            # stock (PENDING-only) prevents semantic double-release. APPROVED is
            # out of scope: a paid coupon use must stay consumed.
            if payment.coupon_id:
                coupons_crud.release_use(session, payment.coupon_id)
            # Restore the credit balance debited when this payment was created.
            # The PENDING-only guard above ensures idempotency (mirrors coupon/stock).
            credit_to_restore = payment.credit_applied or Decimal("0")
            if credit_to_restore > Decimal("0") and payment.application_id:
                from app.api.application.crud import applications_crud

                application = applications_crud.get(session, payment.application_id)
                if application:
                    adjust_application_credit(
                        session,
                        application,
                        credit_to_restore,
                        kind=AuditAction.CREDIT_RESTORED,
                        source="purchase",
                        actor=actor_from_system(),
                        payment=payment,
                    )

        first_approval = (
            new_status == PaymentStatus.APPROVED
            and old_status != PaymentStatus.APPROVED.value
        )
        if first_approval:
            self._enforce_payment_recipient_limits_for_approval(session, payment)

        payment.status = new_status.value

        if new_status == PaymentStatus.APPROVED:
            self._reconcile_payment_fulfillment(
                session,
                payment,
                replace_access=payment.edit_passes and first_approval,
            )

        session.add(payment)
        session.commit()
        session.refresh(payment)
        if first_approval:
            _schedule_committed_webhooks(session, payment)

        return payment


payments_crud = PaymentsCRUD()
