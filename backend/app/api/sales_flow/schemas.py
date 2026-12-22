import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any, Literal, TypedDict

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    TypeAdapter,
    field_validator,
    model_validator,
)
from pydantic import Field as PydanticField
from sqlalchemy import Boolean, Column, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel, String

from app.api.shared.enums import ApplicationLayout, InstallmentInterval
from app.api.shared.theme_schemas import ValidatedTheme
from app.services.restrictions.schemas import (
    assert_restriction_rule_allowed_for_type,
    parse_restriction_rule,
)


class SalesFlowType(StrEnum):
    """Sale model of a flow. Mirrors PopupBase.sale_type plus 'upsale'."""

    application = "application"
    direct = "direct"
    upsale = "upsale"


class SalesFlowVisibility(StrEnum):
    """Listing-only switch (Design D-URL): never affects access, only whether
    the flow appears in the portal's flow listing for its popup."""

    portal_listed = "portal_listed"
    direct_url_only = "direct_url_only"


def recommended_visibility_for_type(
    flow_type: SalesFlowType | str,
) -> SalesFlowVisibility:
    if flow_type == SalesFlowType.direct:
        return SalesFlowVisibility.direct_url_only
    return SalesFlowVisibility.portal_listed


class SalesFlowReviewersMode(StrEnum):
    """Whether a flow uses the popup-level reviewer list or its own (D4)."""

    inherit = "inherit"
    override = "override"


class SalesFlowStatus(StrEnum):
    """A flow's own standing, when it differs from the gathering's.

    One value, and that is the point. `resolve_flow` reads
    `flow.status or popup.status`, so a flow that named itself active would
    keep selling into an event that had ended — the column can only ever be
    used to close something, never to hold it open.

    NULL is the normal state and means the flow follows the gathering. It is
    also how a closed flow is reopened.
    """

    closed = "closed"


class SalesFlowTicketSalesStatus(StrEnum):
    """Whether this way in is selling yet.

    Separate from `status` on purpose. A closed flow is out of circulation:
    it takes no applications and nobody reaches it. A flow whose sales are
    `coming_soon` keeps taking applications and accepting people, who then
    see the flow's coming-soon message instead of a checkout until the
    organiser opens sales. Every purchase path refuses while it is not open.
    """

    open = "open"
    coming_soon = "coming_soon"


# What the coming-soon screen may hold: a heading and a short paragraph.
COMING_SOON_TITLE_MAX_LENGTH = 200
COMING_SOON_MESSAGE_MAX_LENGTH = 2000


def _blank_to_none(value: str | None) -> str | None:
    return (value or "").strip() or None


ComingSoonTitle = Annotated[
    str | None,
    PydanticField(max_length=COMING_SOON_TITLE_MAX_LENGTH),
    AfterValidator(_blank_to_none),
]
ComingSoonMessage = Annotated[
    str | None,
    PydanticField(max_length=COMING_SOON_MESSAGE_MAX_LENGTH),
    AfterValidator(_blank_to_none),
]


class SalesFlowIdentityMode(StrEnum):
    """portal_auth is the only implemented mode in v1; anonymous is reserved
    for a future ticket-code lookup flow (spec: upsale-flow)."""

    portal_auth = "portal_auth"
    anonymous = "anonymous"


class SelectedSalesFlow(BaseModel):
    """Safe checkout identity for the flow selected by the server."""

    id: uuid.UUID
    slug: str
    name: str
    type: SalesFlowType


# Reserved portal path segments a flow slug must never collide with.
# portal/src/app/checkout/[popupSlug]/thank-you/page.tsx is a static Next.js
# segment and always wins routing priority over a dynamic [flowSlug] segment,
# so a flow with either slug would be permanently unreachable.
RESERVED_FLOW_SLUGS = frozenset({"default", "thank-you", "success"})


def validate_flow_slug(value: str) -> str:
    """Reject reserved slugs. Raises ValueError -> 422 via pydantic."""
    if value in RESERVED_FLOW_SLUGS:
        raise ValueError(
            f"'{value}' is a reserved slug and cannot be used for a sales flow"
        )
    return value


class SalesFlowBase(SQLModel):
    """Class A (flow identity) + Class B (inheritable override) columns.

    Design: sdd/sales-flows D1 — every Class B column is NULLABLE; NULL means
    "read the popup column of the same name". They are NOT NULL on
    PopupBase — nullability here is the whole point.
    """

    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    popup_id: uuid.UUID = Field(foreign_key="popups.id", index=True)

    # --- Class A: flow identity (NOT NULL, no fallback) ---
    type: SalesFlowType = Field(
        default=SalesFlowType.application,
        sa_column=Column(String, nullable=False, server_default="application"),
    )
    slug: str = Field(index=True)
    name: str
    visibility: SalesFlowVisibility = Field(
        default=SalesFlowVisibility.portal_listed,
        sa_column=Column(String, nullable=False, server_default="portal_listed"),
    )
    is_default: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    order: int = Field(
        default=0,
        sa_column=Column(Integer, nullable=False, server_default="0"),
    )
    reviewers_mode: SalesFlowReviewersMode = Field(
        default=SalesFlowReviewersMode.inherit,
        sa_column=Column(String, nullable=False, server_default="inherit"),
    )
    identity_mode: SalesFlowIdentityMode = Field(
        default=SalesFlowIdentityMode.portal_auth,
        sa_column=Column(String, nullable=False, server_default="portal_auth"),
    )

    # --- Class C: flow-only. NULL means the flow follows the gathering, which
    # is the normal state; "closed" takes this one way in out of circulation
    # while the gathering carries on. `resolve_flow` reads
    # `flow.status or popup.status`, so this can only ever close something.
    #
    # It exists because a flow somebody has already applied through cannot be
    # deleted — that would discard what they did — and until now there was no
    # other way to stop it selling. ---
    status: str | None = Field(default=None, nullable=True)

    # --- Class C: flow-only. Whether this way in sells yet; see
    # `SalesFlowTicketSalesStatus`. Existing and new flows are open. The two
    # texts are what an accepted buyer reads while it is `coming_soon`; NULL
    # means the portal's own translated default. ---
    ticket_sales_status: SalesFlowTicketSalesStatus = Field(
        default=SalesFlowTicketSalesStatus.open,
        sa_column=Column(String, nullable=False, server_default="open"),
    )
    coming_soon_title: str | None = Field(
        default=None, sa_column=Column(String, nullable=True)
    )
    coming_soon_message: str | None = Field(
        default=None, sa_column=Column(Text, nullable=True)
    )

    # --- Class C: flow-only. NULL = restrictions feature off (design D5/D6,
    # G3 checkpoint 12.8 CONFIRMED 2026-08-04). Closed AND/OR predicate tree
    # over {form_answer, human_profile_field, has_product} — see
    # `app/services/restrictions/schemas.py`. Never an expression language;
    # adding a fourth predicate is a future SDD change, not configuration. ---
    restriction_rule: dict | None = Field(
        default=None, sa_column=Column(JSONB, nullable=True)
    )

    # Sparse overrides for the published tenant and popup themes.
    theme_config: dict | None = Field(
        default=None, sa_column=Column(JSONB, nullable=True)
    )

    # --- Class B: inheritable override (all NULLABLE — NULL = inherit popup) ---
    application_layout: ApplicationLayout | None = Field(default=None, nullable=True)
    requires_application_fee: bool | None = Field(default=None, nullable=True)
    application_fee_amount: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    allows_scholarship: bool | None = Field(default=None, nullable=True)
    allows_incentive: bool | None = Field(default=None, nullable=True)
    allows_coupons: bool | None = Field(default=None, nullable=True)
    # Fees charged at this flow's checkout. A door that sells to volunteers
    # does not add a contribution to their order just because the general
    # one does.
    insurance_enabled: bool | None = Field(default=None, nullable=True)
    insurance_percentage: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(5, 2), nullable=True)
    )
    contribution_enabled: bool | None = Field(default=None, nullable=True)
    contribution_percentage: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(5, 2), nullable=True)
    )
    contribution_label: str | None = Field(default=None, nullable=True)
    contribution_description: str | None = Field(default=None, nullable=True)
    # Payment terms offered at this flow's checkout. All nullable, unlike the
    # popup's NOT NULL originals: a flow that says nothing about installments
    # offers none, which is what a Class B column with no value has always
    # meant here.
    installments_enabled: bool | None = Field(default=None, nullable=True)
    installments_deadline: datetime | None = Field(default=None, nullable=True)
    installments_max: int | None = Field(default=None, nullable=True)
    installments_interval: InstallmentInterval | None = Field(
        default=None, sa_column=Column(String, nullable=True)
    )
    installments_interval_count: int | None = Field(default=None, nullable=True)
    # An invite already names the flow it lands its recipient in, and the
    # check-in email's template is flow-owned, so the timing follows it.
    invites_enabled: bool | None = Field(default=None, nullable=True)
    referrals_enabled: bool | None = Field(default=None, nullable=True)
    max_referrals_per_attendee: int | None = Field(default=None, nullable=True)
    # Whether attendees of other popups in the tenant may share this way in.
    # The flow that receives the people decides, and its own
    # max_referrals_per_attendee caps each of those links.
    cross_popup_referrals_enabled: bool | None = Field(default=None, nullable=True)
    checkin_pass_lead_days: int | None = Field(default=None, nullable=True)
    open_checkout_success_url: str | None = Field(default=None, nullable=True)
    open_checkout_cancel_url: str | None = Field(default=None, nullable=True)
    open_checkout_signing_secret: str | None = Field(default=None, nullable=True)
    # NULL inherits the popup's SimpleFi account; a value routes this flow's
    # new payments and payment operations through its own account.
    simplefi_api_key: str | None = Field(default=None, nullable=True)
    # The account behind the key above, looked up from SimpleFI whenever the
    # key changes and never set by hand. The public key checks the signature
    # of that account's notifications.
    simplefi_merchant_id: str | None = Field(default=None, nullable=True)
    simplefi_merchant_name: str | None = Field(default=None, nullable=True)
    simplefi_webhook_public_key: str | None = Field(default=None, nullable=True)
    simplefi_card_adjustment_pct: Decimal | None = Field(
        default=None,
        ge=-99,
        le=100,
        max_digits=5,
        decimal_places=2,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    simplefi_crypto_adjustment_pct: Decimal | None = Field(
        default=None,
        ge=-99,
        le=100,
        max_digits=5,
        decimal_places=2,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    simplefi_pay_in_full_adjustment_pct: Decimal | None = Field(
        default=None,
        ge=-99,
        le=100,
        max_digits=5,
        decimal_places=2,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    simplefi_installments_adjustment_pct: Decimal | None = Field(
        default=None,
        ge=-99,
        le=100,
        max_digits=5,
        decimal_places=2,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    abandoned_cart_delay_days: int | None = Field(default=None, nullable=True)
    abandoned_cart_repeat_days: int | None = Field(default=None, nullable=True)
    abandoned_cart_max_count: int | None = Field(default=None, nullable=True)
    purchase_reminder_delay_days: int | None = Field(default=None, nullable=True)
    purchase_reminder_repeat_days: int | None = Field(default=None, nullable=True)
    purchase_reminder_max_count: int | None = Field(default=None, nullable=True)
    abandoned_application_delay_days: int | None = Field(default=None, nullable=True)
    abandoned_application_repeat_days: int | None = Field(default=None, nullable=True)
    abandoned_application_max_count: int | None = Field(default=None, nullable=True)


class SalesFlowCreate(BaseModel):
    """Sales flow creation payload (BO). tenant_id is derived server-side."""

    popup_id: uuid.UUID
    # Where this way in takes its configuration from: "fresh" for no copied
    # configuration, or the id of a same-type flow to copy explicitly.
    # Omitted and null values both normalize to fresh in the creation service.
    start_from: str | None = None
    type: SalesFlowType = SalesFlowType.application
    slug: str
    name: str
    visibility: SalesFlowVisibility = SalesFlowVisibility.portal_listed
    is_default: bool = False
    order: int = 0
    reviewers_mode: SalesFlowReviewersMode = SalesFlowReviewersMode.inherit
    identity_mode: SalesFlowIdentityMode = SalesFlowIdentityMode.portal_auth
    application_layout: ApplicationLayout | None = None
    requires_application_fee: bool | None = None
    application_fee_amount: Decimal | None = None
    allows_scholarship: bool | None = None
    allows_incentive: bool | None = None
    allows_coupons: bool | None = None
    insurance_enabled: bool | None = None
    insurance_percentage: Decimal | None = None
    contribution_enabled: bool | None = None
    contribution_percentage: Decimal | None = None
    contribution_label: str | None = None
    contribution_description: str | None = None
    installments_enabled: bool | None = None
    installments_deadline: datetime | None = None
    installments_max: int | None = None
    installments_interval: InstallmentInterval | None = None
    installments_interval_count: int | None = None
    invites_enabled: bool | None = None
    referrals_enabled: bool | None = None
    max_referrals_per_attendee: int | None = None
    cross_popup_referrals_enabled: bool | None = None
    checkin_pass_lead_days: int | None = None
    open_checkout_success_url: str | None = None
    open_checkout_cancel_url: str | None = None
    open_checkout_signing_secret: str | None = None
    simplefi_api_key: str | None = None
    simplefi_card_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_crypto_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_pay_in_full_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_installments_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    abandoned_cart_delay_days: int | None = None
    abandoned_cart_repeat_days: int | None = None
    abandoned_cart_max_count: int | None = None
    purchase_reminder_delay_days: int | None = None
    purchase_reminder_repeat_days: int | None = None
    purchase_reminder_max_count: int | None = None
    abandoned_application_delay_days: int | None = None
    abandoned_application_repeat_days: int | None = None
    abandoned_application_max_count: int | None = None
    restriction_rule: dict | None = None
    theme_config: ValidatedTheme = None

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, v: str) -> str:
        return validate_flow_slug(v)

    @field_validator("restriction_rule")
    @classmethod
    def validate_restriction_rule_shape(cls, v: dict | None) -> dict | None:
        if v is None:
            return v
        parse_restriction_rule(v)  # raises ValueError -> 422 on any bad shape
        return v

    @model_validator(mode="after")
    def apply_recommended_visibility(self) -> "SalesFlowCreate":
        if "visibility" not in self.model_fields_set:
            self.visibility = recommended_visibility_for_type(self.type)
        return self

    @model_validator(mode="after")
    def validate_restriction_rule_for_type(self) -> "SalesFlowCreate":
        assert_restriction_rule_allowed_for_type(
            self.restriction_rule, flow_type=self.type.value
        )
        return self

    model_config = ConfigDict(str_strip_whitespace=True)


class SalesFlowUpdate(BaseModel):
    """Partial update payload (BO). Only provided fields are applied."""

    # Omitted leaves it alone; `null` reopens; "closed" takes it out of
    # circulation. `SalesFlowStatus` has one member on purpose — see its
    # docstring for why "active" must never be settable here.
    status: SalesFlowStatus | None = None
    # Omitted leaves it alone; it can be switched but never cleared.
    ticket_sales_status: SalesFlowTicketSalesStatus | None = None
    # `null` or blank goes back to the portal's translated default.
    coming_soon_title: ComingSoonTitle = None
    coming_soon_message: ComingSoonMessage = None
    type: SalesFlowType | None = None
    slug: str | None = None
    name: str | None = None
    visibility: SalesFlowVisibility | None = None
    is_default: bool | None = None
    order: int | None = None
    reviewers_mode: SalesFlowReviewersMode | None = None
    identity_mode: SalesFlowIdentityMode | None = None
    application_layout: ApplicationLayout | None = None
    requires_application_fee: bool | None = None
    application_fee_amount: Decimal | None = None
    allows_scholarship: bool | None = None
    allows_incentive: bool | None = None
    allows_coupons: bool | None = None
    insurance_enabled: bool | None = None
    insurance_percentage: Decimal | None = None
    contribution_enabled: bool | None = None
    contribution_percentage: Decimal | None = None
    contribution_label: str | None = None
    contribution_description: str | None = None
    installments_enabled: bool | None = None
    installments_deadline: datetime | None = None
    installments_max: int | None = None
    installments_interval: InstallmentInterval | None = None
    installments_interval_count: int | None = None
    invites_enabled: bool | None = None
    referrals_enabled: bool | None = None
    max_referrals_per_attendee: int | None = None
    cross_popup_referrals_enabled: bool | None = None
    checkin_pass_lead_days: int | None = None
    open_checkout_success_url: str | None = None
    open_checkout_cancel_url: str | None = None
    open_checkout_signing_secret: str | None = None
    simplefi_api_key: str | None = None
    simplefi_card_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_crypto_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_pay_in_full_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_installments_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    abandoned_cart_delay_days: int | None = None
    abandoned_cart_repeat_days: int | None = None
    abandoned_cart_max_count: int | None = None
    purchase_reminder_delay_days: int | None = None
    purchase_reminder_repeat_days: int | None = None
    purchase_reminder_max_count: int | None = None
    abandoned_application_delay_days: int | None = None
    abandoned_application_repeat_days: int | None = None
    abandoned_application_max_count: int | None = None
    restriction_rule: dict | None = None
    theme_config: ValidatedTheme = None

    @field_validator("slug")
    @classmethod
    def validate_slug(cls, v: str | None) -> str | None:
        if v is None:
            return v
        return validate_flow_slug(v)

    @field_validator("restriction_rule")
    @classmethod
    def validate_restriction_rule_shape(cls, v: dict | None) -> dict | None:
        if v is None:
            return v
        parse_restriction_rule(v)  # raises ValueError -> 422 on any bad shape
        return v

    @model_validator(mode="after")
    def reject_cleared_ticket_sales_status(self) -> "SalesFlowUpdate":
        if (
            "ticket_sales_status" in self.model_fields_set
            and self.ticket_sales_status is None
        ):
            raise ValueError("ticket_sales_status cannot be null")
        return self


class SalesFlowPublic(SalesFlowBase):
    """Sales flow schema for API responses."""

    id: uuid.UUID
    created_at: datetime | None = None
    updated_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class SalesFlowPriceKind(StrEnum):
    fixed = "fixed"
    from_price = "from"


class SalesFlowPriceSummary(BaseModel):
    """A price display fact that is safe to publish with a Portal flow."""

    amount: Decimal
    currency: str
    kind: SalesFlowPriceKind


class SalesFlowPortalThemeColors(TypedDict, total=False):
    """Theme color tokens safe for a buyer-facing checkout."""

    mode: Literal["light", "dark"]
    primary_color: str
    primary_foreground_color: str
    secondary_color: str
    accent_color: str
    checkout_navbar_bg: str
    checkout_subtitle_color: str
    checkout_bottom_bar_bg_color: str
    checkout_bottom_bar_text_color: str
    checkout_watermark_color: str
    checkout_nav_text_color: str
    checkout_nav_monochrome_emoji: bool | str
    card_background_color: str
    card_foreground_color: str
    border_color: str
    input_color: str


class SalesFlowPortalThemeTypography(TypedDict, total=False):
    """Theme typography tokens safe for a buyer-facing checkout."""

    font_base_size: str
    font_heading_scale: float
    font_family: str
    font_heading_family: str


class SalesFlowPortalThemeConfig(TypedDict, total=False):
    """Narrow selected-flow theme consumed by the Portal ThemeProvider."""

    colors: SalesFlowPortalThemeColors
    typography: SalesFlowPortalThemeTypography
    radius: str
    border_radius: str


_PORTAL_THEME_CONFIG_ADAPTER = TypeAdapter(SalesFlowPortalThemeConfig)


def parse_portal_theme_config(
    value: dict[str, Any] | None,
) -> SalesFlowPortalThemeConfig | None:
    """Validate and narrow persisted JSON before exposing it to the Portal."""
    if value is None:
        return None
    # A sparse override may explicitly clear a group or a single token.
    # The narrow listing only includes concrete values.
    cleaned = {
        key: (
            {k: v for k, v in item.items() if v is not None}
            if isinstance(item, dict)
            else item
        )
        for key, item in value.items()
        if item is not None
    }
    return _PORTAL_THEME_CONFIG_ADAPTER.validate_python(cleaned)


class SalesFlowPortalPublic(BaseModel):
    """What a buyer is told about a way in.

    Deliberately NOT `SalesFlowPublic`. That one extends `SalesFlowBase`, so it
    carries every configuration column a flow owns — including
    `open_checkout_signing_secret`, the HMAC key that signs the order payload
    an external thank-you page verifies. The portal listing is readable by any
    authenticated human of the tenant, which handed each of them the key to
    forge a completed order against that page.

    The portal needs a door's name, its slug and the order to list them in.
    Anything a flow decides about selling is the organiser's business, so it is
    added here one field at a time, on purpose, or not at all.
    """

    id: uuid.UUID
    slug: str
    name: str
    order: int
    # Added deliberately, as this schema's docstring asks. Not configuration:
    # it is whether this way in asks you to apply or lets you buy, which the
    # screen reveals the moment it renders.
    type: SalesFlowType
    # The listing deliberately receives a display fact rather than products or
    # flow configuration. `None` means the server cannot state a price honestly.
    price_summary: SalesFlowPriceSummary | None = None
    # Presentation data is projected through a nested allowlist so arbitrary
    # persisted JSON and internal flow configuration never reach a buyer.
    theme_config: SalesFlowPortalThemeConfig | None = None
    # Whether this way in sells yet, and what an accepted buyer reads while
    # it does not. Written by the organiser for buyers, so safe to publish.
    ticket_sales_status: SalesFlowTicketSalesStatus = SalesFlowTicketSalesStatus.open
    coming_soon_title: str | None = None
    coming_soon_message: str | None = None

    model_config = ConfigDict(from_attributes=True)


class SalesFlowApplicationEntryPublic(SalesFlowPortalPublic):
    """Display settings for the selected application, including its own fee."""

    requires_application_fee: bool
    application_fee_amount: Decimal | None
    application_layout: ApplicationLayout


class SalesFlowCheckoutConfig(BaseModel):
    """What a door's checkout screen needs to know about its own settings.

    The portal used to read these off `PopupPublic`, whose columns stopped
    being edited once each flow owned its configuration (slice 7). The
    checkout then offered a promo code field on a door with coupons off, and
    quoted an insurance or contribution line the payment would not charge.

    An allowlist like `SalesFlowPortalPublic`: every field is something the
    buyer sees on the confirm step anyway. Never widen this to the whole
    `EffectiveFlowConfig`, which carries `open_checkout_signing_secret`.
    Unset values read as off, matching how the payment and coupon paths treat
    them.
    """

    allows_coupons: bool = False
    insurance_enabled: bool = False
    insurance_percentage: Decimal | None = None
    contribution_enabled: bool = False
    contribution_percentage: Decimal | None = None
    contribution_label: str | None = None
    contribution_description: str | None = None
    # While `coming_soon` the checkout shows the message instead of products,
    # and every purchase path refuses.
    ticket_sales_status: SalesFlowTicketSalesStatus = SalesFlowTicketSalesStatus.open
    coming_soon_title: str | None = None
    coming_soon_message: str | None = None


class SalesFlowReadiness(BaseModel):
    """What a flow is missing before it can sell
    (sdd/sales-flows-rediseno slice 8).

    `blockers` and `warnings` carry machine codes, not sentences. The
    backoffice owns the wording, and a code that nobody renders yet is
    still a code the API can add without breaking a client.
    """

    flow_id: uuid.UUID
    enabled_step_count: int
    offered_product_count: int
    form_field_count: int
    has_approval_strategy: bool
    blockers: list[str]
    warnings: list[str]


# Flow-owned configuration, shared by copying, the settings editor and
# build_effective_config. Some fields originated on popups; SimpleFI pricing
# inherits from the popup when a flow value is null.
SIMPLEFI_PRICING_FIELDS: tuple[str, ...] = (
    "simplefi_card_adjustment_pct",
    "simplefi_crypto_adjustment_pct",
    "simplefi_pay_in_full_adjustment_pct",
    "simplefi_installments_adjustment_pct",
)

EFFECTIVE_CONFIG_FIELDS: tuple[str, ...] = (
    "simplefi_card_adjustment_pct",
    "simplefi_crypto_adjustment_pct",
    "simplefi_pay_in_full_adjustment_pct",
    "simplefi_installments_adjustment_pct",
    "application_layout",
    "requires_application_fee",
    "application_fee_amount",
    "allows_scholarship",
    "allows_incentive",
    "allows_coupons",
    "insurance_enabled",
    "insurance_percentage",
    "contribution_enabled",
    "contribution_percentage",
    "contribution_label",
    "contribution_description",
    "installments_enabled",
    "installments_deadline",
    "installments_max",
    "installments_interval",
    "installments_interval_count",
    "invites_enabled",
    "referrals_enabled",
    "max_referrals_per_attendee",
    "cross_popup_referrals_enabled",
    "checkin_pass_lead_days",
    "open_checkout_success_url",
    "open_checkout_cancel_url",
    "open_checkout_signing_secret",
    "abandoned_cart_delay_days",
    "abandoned_cart_repeat_days",
    "abandoned_cart_max_count",
    "purchase_reminder_delay_days",
    "purchase_reminder_repeat_days",
    "purchase_reminder_max_count",
    "abandoned_application_delay_days",
    "abandoned_application_repeat_days",
    "abandoned_application_max_count",
)

# Settings that can only ever do something on a flow people apply to. A door
# that sells has no application to charge for, nobody to award a scholarship
# to, and no half-finished draft to chase.
APPLICATION_ONLY_FIELDS: frozenset[str] = frozenset(
    {
        "application_layout",
        "requires_application_fee",
        "application_fee_amount",
        "allows_scholarship",
        "allows_incentive",
        # Only an application flow can take someone in through a link.
        "cross_popup_referrals_enabled",
        "abandoned_application_delay_days",
        "abandoned_application_repeat_days",
        "abandoned_application_max_count",
    }
)

# The mirror: a buyer who applied first is returned to the portal, so there is
# nowhere external to send them and nothing to sign on the way.
SELLS_ONLY_FIELDS: frozenset[str] = frozenset(
    {
        "open_checkout_success_url",
        "open_checkout_cancel_url",
        "open_checkout_signing_secret",
    }
)


def fields_for(flow_type: str | None) -> tuple[str, ...]:
    """The configuration a flow of this type can actually use.

    Everything outside the two sets above applies to every kind of way in:
    fees, installments, coupons, invites, cart reminders. Only the twelve
    listed are type-bound, and handing a flow the ones it cannot use is worse
    than leaving them empty — an organiser who finds a signing secret on their
    volunteers door has no way to know it was never going to be read.
    """
    excluded = (
        SELLS_ONLY_FIELDS
        if flow_type == SalesFlowType.application.value
        else APPLICATION_ONLY_FIELDS
    )
    return tuple(name for name in EFFECTIVE_CONFIG_FIELDS if name not in excluded)


class FlowSettingsByType(BaseModel):
    """Which settings each kind of flow can use.

    What a kind of flow decides is not a set of preset values — it is which
    questions are worth asking at all. A flow nobody applies to has no
    application fee to charge and no half-finished draft to chase; one that
    never sells anonymously has nowhere to redirect a buyer and nothing to
    sign on the way.

    Served rather than duplicated in the backoffice. That knowledge already
    decides what gets seeded (`fields_for`) and what a copy carries across, so
    a second copy deciding what gets rendered would eventually disagree with
    it — and the screen would offer a setting the server would never keep.
    """

    settings: dict[str, list[str]]


class FlowStartPreview(BaseModel):
    """What a way in would begin with, before anyone commits to opening it.

    Computed by the same code that seeds the flow, so a screen cannot promise
    something creation will not deliver. Deriving this in the frontend would
    mean a second opinion about which settings a kind of door can read, and
    the two would eventually disagree — at which point the preview becomes the
    most confident wrong thing on screen.
    """

    flow_type: SalesFlowType
    # What was resolved: "fresh", "empty", "flow" (a sibling), or "primary"
    # (the way in this gathering already sells through).
    source_kind: str
    source_name: str | None = None
    # Settings that would be filled in, and with what.
    starts_with: dict[str, Any]
    # Settings this kind of door can read that nobody has decided yet.
    left_empty: list[str]
    # Settings the source holds that this kind of door can never read, so they
    # are not carried over. Empty unless copying across kinds.
    not_carried_over: list[str]


class EffectiveFlowConfig(BaseModel):
    """A flow's own channel configuration.

    Since sdd/sales-flows-rediseno slice 7 these columns belong to the
    flow: seeded from the popup when the flow is created, read straight
    from the flow afterwards. Every field is optional because a flow really
    can have none set — a transient flow in a test, or one created through
    a path that predates the seeding. Saying so here is what stops a
    missing value being quietly replaced by someone else's.

    Slice 9 decision (design's "Open Questions" left this shape open):
    this is a **sibling** object, never merged into `PopupPublic`. It is
    built by `sales_flow/resolver.py::build_effective_config` and consumed
    internally by the cutover slices that actually read these columns
    through the flow (email tier resolution — slice 10, coupon allowance —
    slice 11, reminder cadence — slice 10). No API response serializes this
    in slice 9: no consumer needs it publicly yet, and inventing an unused
    public surface would be scope creep on top of the URL/resolver work
    this slice is actually chartered to deliver.
    """

    simplefi_card_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_crypto_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_pay_in_full_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    simplefi_installments_adjustment_pct: Decimal | None = Field(
        default=None, ge=-99, le=100, max_digits=5, decimal_places=2
    )
    application_layout: ApplicationLayout | None = None
    requires_application_fee: bool | None = None
    application_fee_amount: Decimal | None = None
    allows_scholarship: bool | None = None
    allows_incentive: bool | None = None
    allows_coupons: bool | None = None
    insurance_enabled: bool | None = None
    insurance_percentage: Decimal | None = None
    contribution_enabled: bool | None = None
    contribution_percentage: Decimal | None = None
    contribution_label: str | None = None
    contribution_description: str | None = None
    installments_enabled: bool | None = None
    installments_deadline: datetime | None = None
    installments_max: int | None = None
    installments_interval: InstallmentInterval | None = None
    installments_interval_count: int | None = None
    invites_enabled: bool | None = None
    referrals_enabled: bool | None = None
    max_referrals_per_attendee: int | None = None
    cross_popup_referrals_enabled: bool | None = None
    checkin_pass_lead_days: int | None = None
    open_checkout_success_url: str | None = None
    open_checkout_cancel_url: str | None = None
    open_checkout_signing_secret: str | None = None
    abandoned_cart_delay_days: int | None = None
    abandoned_cart_repeat_days: int | None = None
    abandoned_cart_max_count: int | None = None
    purchase_reminder_delay_days: int | None = None
    purchase_reminder_repeat_days: int | None = None
    purchase_reminder_max_count: int | None = None
    abandoned_application_delay_days: int | None = None
    abandoned_application_repeat_days: int | None = None
    abandoned_application_max_count: int | None = None
