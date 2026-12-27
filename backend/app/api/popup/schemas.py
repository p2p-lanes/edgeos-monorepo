import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    HttpUrl,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlalchemy import Boolean, Column, Integer, Numeric, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlmodel import Field, SQLModel, String

from app.api.shared.enums import (
    ApplicationLayout,
    CheckoutMode,
    InstallmentInterval,
    SaleType,
    SimpleFiSuccessBehavior,
    derive_checkout_mode,
)
from app.api.shared.theme_schemas import ValidatedTheme
from app.core.config import settings
from app.utils.calendar_date import CalendarDate
from app.utils.utils import slugify


def validate_popup_date_range(start_date: date | None, end_date: date | None) -> None:
    """Reject a popup whose end date comes before its start date.

    Either side may be missing.
    """
    if start_date is None or end_date is None:
        return
    if end_date < start_date:
        raise ValueError("end_date cannot be before start_date")


def validate_popup_insurance_config(enabled: bool, pct: "Decimal | None") -> None:
    """Validate insurance_percentage bounds when insurance is enabled.

    Raises ValueError if enabled=True and pct is None, <= 0, or > 100.
    """
    if not enabled:
        return
    if pct is None or pct <= 0:
        raise ValueError(
            "insurance_percentage must be > 0 when insurance_enabled is True"
        )
    if pct > 100:
        raise ValueError(
            "insurance_percentage must be <= 100 (it represents a percentage)"
        )


def validate_popup_contribution_config(enabled: bool, pct: "Decimal | None") -> None:
    """Validate contribution_percentage bounds when contribution is enabled.

    Raises ValueError if enabled=True and pct is None, <= 0, or > 100.
    """
    if not enabled:
        return
    if pct is None or pct <= 0:
        raise ValueError(
            "contribution_percentage must be > 0 when contribution_enabled is True"
        )
    if pct > 100:
        raise ValueError(
            "contribution_percentage must be <= 100 (it represents a percentage)"
        )


def _validate_directory_fields(value: list[dict] | None) -> list[dict] | None:
    if value is None:
        return None
    seen: set[str] = set()
    human_keys = {
        "first_name",
        "last_name",
        "email",
        "telegram",
        "residence",
        "age",
        "gender",
    }
    for field in value:
        if not isinstance(field, dict):
            raise ValueError("Each directory field must be an object")
        field_id = field.get("id")
        label = field.get("label")
        source = field.get("source")
        key = field.get("key")
        if not isinstance(field_id, str) or not re.fullmatch(
            r"[a-z][a-z0-9_]{0,63}", field_id
        ):
            raise ValueError("Directory field ids must be lowercase identifiers")
        if field_id in seen:
            raise ValueError("Directory field ids must be unique")
        seen.add(field_id)
        if not isinstance(label, str) or not label.strip():
            raise ValueError("Directory field labels are required")
        if source not in {"human", "application", "attendee"}:
            raise ValueError("Unsupported directory field source")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("Directory field source keys are required")
        if source == "human" and key not in human_keys:
            raise ValueError("Unsupported Human directory field")
        if "shareable" in field and not isinstance(field["shareable"], bool):
            raise ValueError("Directory field shareable must be boolean")
    return value


def validate_popup_installments_config(
    enabled: bool,
    max_installments: int | None,
    deadline: "datetime | None",
    interval_count: int,
) -> None:
    """Validate installment-plan configuration bounds.

    - When enabled, installments_max and installments_deadline must be set.
    - installments_max must be within [2, MAX_ALLOWED_INSTALLMENTS] (SimpleFi accepts [2, 12]).
    - installments_interval_count must be >= 1.
    """
    if interval_count < 1:
        raise ValueError("installments_interval_count must be >= 1")
    if not enabled:
        return
    if max_installments is None:
        raise ValueError(
            "installments_max is required when installments_enabled is True"
        )
    if max_installments < 2 or max_installments > settings.MAX_ALLOWED_INSTALLMENTS:
        raise ValueError(
            "installments_max must be between 2 and "
            f"{settings.MAX_ALLOWED_INSTALLMENTS} (SimpleFi limits)"
        )
    if deadline is None:
        raise ValueError(
            "installments_deadline is required when installments_enabled is True"
        )


# Automatic reminder types, one config block per type on the popup. Each value
# equals the EmailTemplateType it dispatches, so the column prefix maps 1:1 to
# the template_type recorded in email_logs.
REMINDER_TYPES = ("abandoned_cart", "purchase_reminder", "abandoned_application")


def validate_reminder_config(
    reminder_label: str,
    delay_days: int | None,
    repeat_days: int | None,
    max_count: int | None,
) -> None:
    """Validate one automatic-reminder cadence block.

    ``delay_days`` is the master switch: null disables the reminder entirely.
    Any value that is set must be a positive number of days/sends, and the
    repeat/cap cadence is only meaningful once ``delay_days`` turns the
    reminder on.
    """
    for name, value in (
        (f"{reminder_label}_delay_days", delay_days),
        (f"{reminder_label}_repeat_days", repeat_days),
        (f"{reminder_label}_max_count", max_count),
    ):
        if value is not None and value <= 0:
            raise ValueError(f"{name} must be a positive number")
    if delay_days is None and (repeat_days is not None or max_count is not None):
        raise ValueError(
            f"{reminder_label}_delay_days is required to enable the "
            f"{reminder_label} reminder before setting its repeat/max cadence"
        )


# Bound the actual payload size consistently with TextEncoder in both frontends.
CUSTOM_HOME_HTML_MAX_BYTES = 200_000


def normalize_custom_home_html(value: str | None) -> str | None:
    normalized = value if value and value.strip() else None
    if (
        normalized is not None
        and len(normalized.encode("utf-8")) > CUSTOM_HOME_HTML_MAX_BYTES
    ):
        raise ValueError(
            f"html must be {CUSTOM_HOME_HTML_MAX_BYTES} UTF-8 bytes or fewer"
        )
    return normalized


class PopupHomeUpdate(SQLModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    html: str | None = None
    version: int = Field(ge=0)

    @field_validator("html")
    @classmethod
    def validate_html(cls, value: str | None) -> str | None:
        return normalize_custom_home_html(value)


class PopupHomeAdmin(SQLModel):
    enabled: bool
    html: str | None = None
    version: int = Field(ge=0)
    updated_at: datetime | None = None


class PopupHomePublic(SQLModel):
    html: str
    version: int = Field(ge=1)
    updated_at: datetime


class PopupSidebarLink(BaseModel):
    id: str = Field(min_length=1)
    label: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
    ]
    url: str = Field(max_length=2048)
    icon: Literal["house", "calendar", "map-pin", "link"] | None = None

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        message = "Use an absolute HTTPS URL without credentials"
        if (
            not re.match(r"^https://[^/?#]", value, re.IGNORECASE)
            or "\\" in value
            or any(
                char.isspace() or ord(char) < 32 or 127 <= ord(char) <= 159
                for char in value
            )
        ):
            raise ValueError(message)
        try:
            authority = urlsplit(value).netloc
            parsed = HttpUrl(value)
        except ValueError as exc:
            raise ValueError(message) from exc
        if not parsed.host or "@" in authority:
            raise ValueError(message)
        return value


class PopupSidebarSection(BaseModel):
    id: str
    type: Literal["section"]
    title: str | None = None
    group: Literal["commerce", "checkouts", "community"] | None = None
    items: list[str]
    links: list[PopupSidebarLink]


class PopupSidebarItem(BaseModel):
    id: str
    type: Literal["item"]
    resource: str


class PopupSidebarConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    layout: list[PopupSidebarSection | PopupSidebarItem]
    hidden_items: list[str] = Field(default_factory=list)


ALLOWED_CURRENCIES = ("USD", "ARS", "EUR")


def validate_currency_value(value: str | None) -> str | None:
    if value is None:
        return value
    normalized = value.upper()
    if normalized not in ALLOWED_CURRENCIES:
        raise ValueError(f"currency must be one of {ALLOWED_CURRENCIES}")
    return normalized


def validate_optional_url(value: str | None) -> str | None:
    """Validate an optional absolute http(s) URL, normalizing blanks to None.

    Used for the per-popup open-checkout redirect URLs that are forwarded to
    SimpleFi. A malformed value would break payment creation, so reject
    anything that is not an absolute http(s) URL.
    """
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if not stripped.startswith(("http://", "https://")):
        raise ValueError("URL must start with http:// or https://")
    return stripped


def resolve_checkout_mode(
    sale_type: SaleType, checkout_mode: CheckoutMode | None
) -> CheckoutMode:
    derived_checkout_mode = derive_checkout_mode(sale_type)
    if checkout_mode is not None and checkout_mode != derived_checkout_mode:
        raise ValueError("checkout_mode is derived from sale_type and cannot conflict")
    return derived_checkout_mode


class PopupStatus(StrEnum):
    draft = "draft"
    active = "active"
    archived = "archived"
    ended = "ended"


class CalendarAccess(StrEnum):
    """Who can open the popup's event calendar (``app.services.calendar_access``)."""

    public = "public"
    signed_in = "signed_in"
    accepted = "accepted"
    ticket = "ticket"
    closed = "closed"


class PopupBase(SQLModel):
    name: str = Field(index=True)
    tagline: str | None = None
    location: str | None = None
    slug: str = Field(index=True)
    tenant_id: uuid.UUID = Field(foreign_key="tenants.id", index=True)
    start_date: date | None = None
    end_date: date | None = None
    status: PopupStatus = PopupStatus.draft
    visible_in_portal: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default="true"),
    )
    sale_type: SaleType = Field(
        default=SaleType.application,
        sa_column=Column(String, nullable=False, server_default="application"),
    )
    checkout_mode: CheckoutMode = Field(
        default=CheckoutMode.pass_system,
        sa_column=Column(String, nullable=False, server_default="pass_system"),
    )
    allows_coupons: bool | None = False
    allows_scholarship: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    allows_incentive: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    image_url: str | None = None
    icon_url: str | None = None
    express_checkout_background: str | None = None
    web_url: str | None = None
    blog_url: str | None = None
    twitter_url: str | None = None
    simplefi_api_key: str | None = None
    # Looked up from SimpleFI whenever the API key changes; never set by hand.
    simplefi_merchant_id: str | None = None
    simplefi_merchant_name: str | None = None
    simplefi_webhook_public_key: str | None = None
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
    # Forwarded to SimpleFi as redirect_urls.success_behavior on every payment
    # created for this popup. Manual (SimpleFi's default) keeps the buyer on
    # SimpleFi's checkout until they click through to the success URL.
    simplefi_success_behavior: SimpleFiSuccessBehavior = Field(
        default=SimpleFiSuccessBehavior.manual,
        sa_column=Column(String, nullable=False, server_default="manual"),
    )
    terms_and_conditions_url: str | None = None
    # Per-popup redirect URLs for the open-checkout flow. When set, they
    # override the default portal thank-you / cancel pages forwarded to
    # SimpleFi. Null falls back to the derived portal URLs.
    open_checkout_success_url: str | None = None
    open_checkout_cancel_url: str | None = None
    # Shared secret used to HMAC-sign the order payload appended to the success
    # URL, so an external thank-you page can verify it. Dedicated per popup —
    # never the global SECRET_KEY. When null, the success redirect is sent
    # without a signed payload.
    open_checkout_signing_secret: str | None = None
    invoice_company_name: str | None = None
    invoice_company_address: str | None = None
    invoice_company_email: str | None = None
    currency: str = Field(default="USD", max_length=3)
    requires_application_fee: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    application_fee_amount: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(10, 2), nullable=True),
    )
    custom_home_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    theme_config: dict | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    # Per-gathering portal navigation layout. Items are resource identifiers
    # plus custom external links; permissions are still computed independently.
    sidebar_config: dict | None = Field(
        default=None,
        sa_column=Column(JSONB, nullable=True),
    )
    favicon_url: str | None = None
    default_language: str = Field(default="en")
    supported_languages: list[str] = Field(
        default=["en"],
        sa_column=Column(ARRAY(String), nullable=False, server_default="{en}"),
    )
    insurance_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    insurance_percentage: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    contribution_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    contribution_percentage: Decimal | None = Field(
        default=None,
        sa_column=Column(Numeric(5, 2), nullable=True),
    )
    contribution_label: str | None = Field(default=None, max_length=255)
    contribution_description: str | None = Field(
        default=None,
        sa_column=Column(Text(), nullable=True),
    )
    application_layout: ApplicationLayout = Field(
        default=ApplicationLayout.single_page,
        sa_column=Column(String, nullable=False, server_default="single_page"),
    )
    calendar_access: CalendarAccess = Field(
        default=CalendarAccess.public,
        sa_column=Column(String, nullable=False, server_default="public"),
    )
    self_check_in_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    # Days before start_date to send the scheduled check-in pass email.
    # Null disables the check-in pass for this popup; a positive value enables
    # it and sets the lead time. Read by the check-in pass cron dispatcher.
    checkin_pass_lead_days: int | None = Field(default=None, nullable=True)
    # Default minimum number of nights an accommodation booking must cover.
    # A room type overrides it with its own `min_stay_override`.
    accommodation_min_stay: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False, server_default="1"),
    )
    show_attendee_directory: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    directory_fields: list[dict] = Field(
        default_factory=list,
        sa_column=Column(JSONB, nullable=False, server_default="[]"),
    )

    @field_validator("directory_fields")
    @classmethod
    def validate_directory_fields_config(cls, value: list[dict]) -> list[dict]:
        return _validate_directory_fields(value) or []

    # The ticket records of this gathering are missing or only partly loaded
    # (e.g. it was imported), so having no ticket on record does not mean the
    # person did not go. Profile stats then count accepted applications too.
    tickets_incomplete: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    # Badges in this popup: peer giving in the directory, check-ins counting
    # toward badge rules, policies and admin awards tied to it, and the badge
    # section of the portal profile while this popup is the one open.
    badges_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    edit_passes_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    # Groups-rework: per-popup feature flags for invite/referral/group-private-events
    invites_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    referrals_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    group_private_events_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    # Per-attendee referral limit: max_uses applied to each referral link.
    # null = unlimited. Default 10.
    max_referrals_per_attendee: int | None = Field(default=10, nullable=True)
    installments_enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default="false"),
    )
    installments_deadline: datetime | None = None
    installments_max: int | None = Field(default=None, nullable=True)
    installments_interval: InstallmentInterval = Field(
        default=InstallmentInterval.month,
        sa_column=Column(String, nullable=False, server_default="month"),
    )
    installments_interval_count: int = Field(
        default=1,
        sa_column=Column(Integer, nullable=False, server_default="1"),
    )
    # --- Automatic reminder cadence (read by the reminder dispatch cron) ---
    # One block per reminder type. `_delay_days` is the switch: null disables
    # the reminder; a positive value is the number of days after the triggering
    # condition (cart abandoned / application accepted without purchase /
    # application left in draft) before the FIRST send. `_repeat_days` re-sends
    # every N days after that (null = single send); `_max_count` caps the total
    # number of sends. Cadence and cap are enforced by the job against the
    # email_logs history, so no reminder-tracking state lives on the popup.
    abandoned_cart_delay_days: int | None = Field(default=None, nullable=True)
    abandoned_cart_repeat_days: int | None = Field(default=None, nullable=True)
    abandoned_cart_max_count: int | None = Field(default=None, nullable=True)
    purchase_reminder_delay_days: int | None = Field(default=None, nullable=True)
    purchase_reminder_repeat_days: int | None = Field(default=None, nullable=True)
    purchase_reminder_max_count: int | None = Field(default=None, nullable=True)
    abandoned_application_delay_days: int | None = Field(default=None, nullable=True)
    abandoned_application_repeat_days: int | None = Field(default=None, nullable=True)
    abandoned_application_max_count: int | None = Field(default=None, nullable=True)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return validate_currency_value(value) or "USD"


class PopupCreate(SQLModel):
    tenant_id: uuid.UUID | None = None
    name: str = Field(max_length=255)
    tagline: str | None = None
    location: str | None = None
    slug: str = ""
    start_date: CalendarDate | None = None
    end_date: CalendarDate | None = None
    status: PopupStatus = PopupStatus.draft
    visible_in_portal: bool = True
    sale_type: SaleType = SaleType.application
    checkout_mode: CheckoutMode | None = None
    allows_coupons: bool | None = False
    allows_scholarship: bool | None = False
    allows_incentive: bool | None = False
    image_url: str | None = None
    icon_url: str | None = None
    express_checkout_background: str | None = None
    web_url: str | None = None
    blog_url: str | None = None
    twitter_url: str | None = None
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
    simplefi_success_behavior: SimpleFiSuccessBehavior = SimpleFiSuccessBehavior.manual
    terms_and_conditions_url: str | None = None
    open_checkout_success_url: str | None = None
    open_checkout_cancel_url: str | None = None
    open_checkout_signing_secret: str | None = None
    invoice_company_name: str | None = None
    invoice_company_address: str | None = None
    invoice_company_email: str | None = None
    currency: str = Field(default="USD", max_length=3)
    requires_application_fee: bool = False
    application_fee_amount: Decimal | None = None
    theme_config: ValidatedTheme = None
    sidebar_config: PopupSidebarConfig | None = None
    favicon_url: str | None = None
    default_language: str = "en"
    supported_languages: list[str] = ["en"]
    insurance_enabled: bool = False
    insurance_percentage: Decimal | None = None
    contribution_enabled: bool = False
    contribution_percentage: Decimal | None = None
    contribution_label: str | None = None
    contribution_description: str | None = None
    application_layout: ApplicationLayout = ApplicationLayout.single_page
    calendar_access: CalendarAccess = CalendarAccess.public
    self_check_in_enabled: bool = False
    show_attendee_directory: bool = False
    badges_enabled: bool = False
    edit_passes_enabled: bool = False
    installments_enabled: bool = False
    installments_deadline: datetime | None = None
    installments_max: int | None = None
    installments_interval: InstallmentInterval = InstallmentInterval.month
    installments_interval_count: int = 1
    checkin_pass_lead_days: int | None = None
    accommodation_min_stay: int = 1
    abandoned_cart_delay_days: int | None = None
    abandoned_cart_repeat_days: int | None = None
    abandoned_cart_max_count: int | None = None
    purchase_reminder_delay_days: int | None = None
    purchase_reminder_repeat_days: int | None = None
    purchase_reminder_max_count: int | None = None
    abandoned_application_delay_days: int | None = None
    abandoned_application_repeat_days: int | None = None
    abandoned_application_max_count: int | None = None

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        return validate_currency_value(value) or "USD"

    @field_validator("open_checkout_success_url", "open_checkout_cancel_url")
    @classmethod
    def validate_open_checkout_urls(cls, value: str | None) -> str | None:
        return validate_optional_url(value)

    @field_validator("checkin_pass_lead_days")
    @classmethod
    def validate_checkin_pass_lead_days(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("checkin_pass_lead_days must be a positive number of days")
        return value

    @model_validator(mode="after")
    def generate_slug(self) -> Self:
        self.slug = slugify(self.name)
        self.checkout_mode = resolve_checkout_mode(self.sale_type, self.checkout_mode)
        if self.requires_application_fee and (
            not self.application_fee_amount or self.application_fee_amount <= 0
        ):
            raise ValueError(
                "application_fee_amount must be greater than 0 when requires_application_fee is True"
            )
        validate_popup_date_range(self.start_date, self.end_date)
        validate_popup_insurance_config(
            self.insurance_enabled, self.insurance_percentage
        )
        validate_popup_contribution_config(
            self.contribution_enabled, self.contribution_percentage
        )
        validate_popup_installments_config(
            self.installments_enabled,
            self.installments_max,
            self.installments_deadline,
            self.installments_interval_count,
        )
        validate_reminder_config(
            "abandoned_cart",
            self.abandoned_cart_delay_days,
            self.abandoned_cart_repeat_days,
            self.abandoned_cart_max_count,
        )
        validate_reminder_config(
            "purchase_reminder",
            self.purchase_reminder_delay_days,
            self.purchase_reminder_repeat_days,
            self.purchase_reminder_max_count,
        )
        validate_reminder_config(
            "abandoned_application",
            self.abandoned_application_delay_days,
            self.abandoned_application_repeat_days,
            self.abandoned_application_max_count,
        )
        return self


class PopupUpdate(SQLModel):
    # Reject unknown fields so deprecated ones (e.g., the removed
    # tier_progression_enabled) are surfaced as 422 instead of silently ignored.
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    tagline: str | None = None
    location: str | None = None
    slug: str | None = None
    status: PopupStatus | None = None
    visible_in_portal: bool | None = None
    sale_type: SaleType | None = None
    checkout_mode: CheckoutMode | None = None
    start_date: CalendarDate | None = None
    end_date: CalendarDate | None = None
    allows_coupons: bool | None = None
    allows_scholarship: bool | None = None
    allows_incentive: bool | None = None
    image_url: str | None = None
    icon_url: str | None = None
    express_checkout_background: str | None = None
    web_url: str | None = None
    blog_url: str | None = None
    twitter_url: str | None = None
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
    simplefi_success_behavior: SimpleFiSuccessBehavior | None = None
    terms_and_conditions_url: str | None = None
    open_checkout_success_url: str | None = None
    open_checkout_cancel_url: str | None = None
    open_checkout_signing_secret: str | None = None
    invoice_company_name: str | None = None
    invoice_company_address: str | None = None
    invoice_company_email: str | None = None
    currency: str | None = Field(default=None, max_length=3)
    requires_application_fee: bool | None = None
    application_fee_amount: Decimal | None = None
    theme_config: ValidatedTheme = None
    sidebar_config: PopupSidebarConfig | None = None
    favicon_url: str | None = None
    default_language: str | None = None
    supported_languages: list[str] | None = None
    insurance_enabled: bool | None = None
    insurance_percentage: Decimal | None = None
    contribution_enabled: bool | None = None
    contribution_percentage: Decimal | None = None
    contribution_label: str | None = None
    contribution_description: str | None = None
    application_layout: ApplicationLayout | None = None
    calendar_access: CalendarAccess | None = None
    self_check_in_enabled: bool | None = None
    show_attendee_directory: bool | None = None
    directory_fields: list[dict] | None = None

    @field_validator("directory_fields")
    @classmethod
    def validate_directory_fields_update(
        cls, value: list[dict] | None
    ) -> list[dict] | None:
        return _validate_directory_fields(value)

    tickets_incomplete: bool | None = None
    badges_enabled: bool | None = None
    edit_passes_enabled: bool | None = None
    installments_enabled: bool | None = None
    installments_deadline: datetime | None = None
    installments_max: int | None = None
    installments_interval: InstallmentInterval | None = None
    installments_interval_count: int | None = None
    checkin_pass_lead_days: int | None = None
    accommodation_min_stay: int | None = None
    invites_enabled: bool | None = None
    referrals_enabled: bool | None = None
    group_private_events_enabled: bool | None = None
    max_referrals_per_attendee: int | None = None
    abandoned_cart_delay_days: int | None = None
    abandoned_cart_repeat_days: int | None = None
    abandoned_cart_max_count: int | None = None
    purchase_reminder_delay_days: int | None = None
    purchase_reminder_repeat_days: int | None = None
    purchase_reminder_max_count: int | None = None
    abandoned_application_delay_days: int | None = None
    abandoned_application_repeat_days: int | None = None
    abandoned_application_max_count: int | None = None

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        return validate_currency_value(value)

    @field_validator("open_checkout_success_url", "open_checkout_cancel_url")
    @classmethod
    def validate_open_checkout_urls(cls, value: str | None) -> str | None:
        return validate_optional_url(value)

    @field_validator("checkin_pass_lead_days")
    @classmethod
    def validate_checkin_pass_lead_days(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("checkin_pass_lead_days must be a positive number of days")
        return value

    @field_validator("max_referrals_per_attendee")
    @classmethod
    def validate_max_referrals_per_attendee(cls, value: int | None) -> int | None:
        if value is not None and value < 1:
            raise ValueError(
                "max_referrals_per_attendee must be a positive integer or null (unlimited)"
            )
        return value

    @field_validator(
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
    @classmethod
    def validate_reminder_positive(cls, value: int | None) -> int | None:
        # Partial updates can't cross-validate delay-vs-cadence without the
        # persisted row; the dispatcher treats a null delay as "off" regardless,
        # so here we only guard positivity. Full coherence is enforced on create.
        if value is not None and value <= 0:
            raise ValueError("reminder day/count values must be positive")
        return value

    @model_validator(mode="after")
    def validate_fee_config(self) -> Self:
        if self.sale_type is None:
            if self.checkout_mode is not None:
                raise ValueError(
                    "checkout_mode is derived from sale_type and cannot be updated directly"
                )
        else:
            self.checkout_mode = resolve_checkout_mode(
                self.sale_type, self.checkout_mode
            )
        if self.requires_application_fee is True and (
            not self.application_fee_amount or self.application_fee_amount <= 0
        ):
            raise ValueError(
                "application_fee_amount must be greater than 0 when requires_application_fee is True"
            )
        # Validate insurance only when insurance_enabled is explicitly set to True
        if self.insurance_enabled is True:
            validate_popup_insurance_config(True, self.insurance_percentage)
        # Validate contribution only when contribution_enabled is explicitly set to True
        if self.contribution_enabled is True:
            validate_popup_contribution_config(True, self.contribution_percentage)
        # Validate installments only when caller is explicitly enabling them. For
        # partial updates that touch only sub-fields we can't cross-validate
        # without loading the persisted row, so the router/CRUD layer is
        # responsible for re-validating after merge.
        if self.installments_enabled is True:
            validate_popup_installments_config(
                True,
                self.installments_max,
                self.installments_deadline,
                self.installments_interval_count
                if self.installments_interval_count is not None
                else 1,
            )
        elif self.installments_interval_count is not None:
            if self.installments_interval_count < 1:
                raise ValueError("installments_interval_count must be >= 1")
        return self


class PopupPublic(SQLModel):
    """Public popup schema — excludes sensitive/internal fields."""

    # Lightweight publication signal. The potentially large source document
    # lives behind the dedicated /home resource and never rides popup payloads.
    custom_home_enabled: bool = False

    id: uuid.UUID
    name: str
    tagline: str | None = None
    location: str | None = None
    slug: str
    status: PopupStatus = PopupStatus.draft
    # Read-only: ``status`` with ``active`` read as ``ended`` once the last day
    # is over in the gathering's timezone (app.api.popup.status). Use it for
    # recap/read-only behavior; ``status`` stays the stored, editable value.
    effective_status: PopupStatus | None = None
    sale_type: SaleType = SaleType.application
    checkout_mode: CheckoutMode = CheckoutMode.pass_system
    # What the gathering's doors do, which `sale_type` cannot say once a
    # gathering can both take applications and sell directly
    # (sdd/sales-flows-rediseno slice 6). Derived from the flows, never
    # stored. The defaults match what a popup with no doors used to imply.
    takes_applications: bool = True
    sells_directly: bool = False
    visible_in_portal: bool = True
    start_date: date | None = None
    end_date: date | None = None
    # Read-only: the IANA timezone the gathering's calendar days are read in
    # (its event settings, UTC when unset). Stamped by the portal popup
    # endpoints; null where a payload does not stamp it.
    timezone: str | None = None
    image_url: str | None = None
    icon_url: str | None = None
    express_checkout_background: str | None = None
    web_url: str | None = None
    blog_url: str | None = None
    twitter_url: str | None = None
    allows_coupons: bool | None = False
    allows_scholarship: bool = False
    currency: str = "USD"
    terms_and_conditions_url: str | None = None
    invoice_company_name: str | None = None
    invoice_company_address: str | None = None
    invoice_company_email: str | None = None
    requires_application_fee: bool = False
    application_fee_amount: Decimal | None = None
    theme_config: dict | None = None
    sidebar_config: dict | None = None
    favicon_url: str | None = None
    default_language: str = "en"
    supported_languages: list[str] = ["en"]
    insurance_enabled: bool = False
    insurance_percentage: Decimal | None = None
    contribution_enabled: bool = False
    contribution_percentage: Decimal | None = None
    contribution_label: str | None = None
    contribution_description: str | None = None
    application_layout: ApplicationLayout = ApplicationLayout.single_page
    calendar_access: CalendarAccess = CalendarAccess.public
    # Read-only: whether the caller has anything to see in the calendar, so the
    # portal knows when to offer it. Stamped per caller by the popup endpoints.
    events_enabled: bool = True
    accommodation_min_stay: int = 1
    show_attendee_directory: bool = False
    directory_fields: list[dict] = []
    badges_enabled: bool = False
    edit_passes_enabled: bool = False
    # groups-rework feature flags (portal needs these to gate nav/UI)
    invites_enabled: bool = False
    referrals_enabled: bool = False
    group_private_events_enabled: bool = False
    max_referrals_per_attendee: int | None = 10
    installments_enabled: bool = False
    installments_deadline: datetime | None = None
    installments_max: int | None = None
    installments_interval: InstallmentInterval = InstallmentInterval.month
    installments_interval_count: int = 1


class PopupCheckInPublic(BaseModel):
    """Allowlisted operational data for scanners, independent of admin schemas."""

    id: uuid.UUID
    name: str
    tagline: str | None = None
    location: str | None = None
    slug: str
    status: PopupStatus
    start_date: date | None = None
    end_date: date | None = None
    image_url: str | None = None
    self_check_in_enabled: bool = False

    model_config = ConfigDict(from_attributes=True)


class PopupAdmin(PopupBase):
    """Admin popup schema — all fields including sensitive ones."""

    id: uuid.UUID
    # Read-only: ``status`` with ``active`` read as ``ended`` once the last day
    # is over in the gathering's timezone (app.api.popup.status). Use it for
    # recap/read-only behavior; ``status`` stays the stored, editable value.
    effective_status: PopupStatus | None = None
    # Same derived pair the portal reads, so the backoffice list can say what
    # a gathering actually does instead of echoing a column nothing honours.
    takes_applications: bool = True
    sells_directly: bool = False


class CheckoutPreviewTokenPublic(SQLModel):
    """Short-lived token that unlocks the checkout runtime for a live preview.

    Handed to the portal's preview page so it can render a popup that is still
    draft. See ``app.utils.checkout_preview``.
    """

    token: str
    expires_at: datetime
