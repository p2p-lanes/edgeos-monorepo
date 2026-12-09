import datetime
import hashlib
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import TYPE_CHECKING, Any

import aiosmtplib
from jinja2 import Environment, FileSystemLoader, TemplateNotFound
from jinja2.sandbox import SandboxedEnvironment
from loguru import logger
from premailer import transform
from sqlmodel import Session

from app.api.email_template.schemas import EmailTemplateType, TemplateScope
from app.core.config import settings
from app.services.email.templates import (
    TEMPLATE_TYPE_TO_FILE,
    AbandonedApplicationContext,
    AbandonedCartContext,
    ApplicationAcceptedContext,
    ApplicationAcceptedScholarshipRejectedContext,
    ApplicationAcceptedWithDiscountContext,
    ApplicationAcceptedWithIncentiveContext,
    ApplicationReceivedContext,
    ApplicationRejectedContext,
    CheckInPassContext,
    EditPassesConfirmedContext,
    EmailTemplates,
    EventApprovalApprovedContext,
    EventApprovalRejectedContext,
    EventCancelledContext,
    EventHostMessageContext,
    EventInvitationContext,
    EventRsvpCancelledContext,
    EventUpdatedContext,
    LoginCodeHumanContext,
    LoginCodeUserContext,
    PaymentApprovalNeedsReviewContext,
    PaymentConfirmedContext,
    PurchaseReminderContext,
    SilentUndefined,
    TrialEndedContext,
    TrialReminderContext,
    TrialWelcomeContext,
    coerce_email_template_type,
    get_template_scope,
    log_missing_template_variables,
)

if TYPE_CHECKING:
    from app.api.email_template.models import EmailTemplates
    from app.api.payment.models import Payments


CURRENCY_SYMBOLS: dict[str, str] = {"USD": "$", "ARS": "$", "EUR": "€"}


def recipient_ref(to: str | list[str] | None) -> str:
    """Non-personal reference to email recipient(s), safe to log.

    Logs must not contain email addresses. A short SHA-256 of the normalized
    address still lets operators correlate log lines for the same recipient
    (and match them against ``email_logs`` offline) without exposing it.
    """
    addresses = to if isinstance(to, list) else [to] if to else []
    if not addresses:
        return "none"
    refs = [
        hashlib.sha256(addr.strip().lower().encode()).hexdigest()[:12]
        for addr in addresses
    ]
    return ",".join(refs)


def _smtp_error_summary(exc: Exception) -> str:
    """Exception summary without its message, which may echo the recipient."""
    code = getattr(exc, "code", None)
    name = type(exc).__name__
    return f"{name} (code {code})" if code is not None else name


@dataclass
class EmailAttachment:
    """A file attachment for an email."""

    filename: str
    content: bytes
    mime_type: str = "application/octet-stream"


@dataclass(frozen=True)
class SMTPDeliveryConfig:
    hostname: str
    port: int
    start_tls: bool
    use_tls: bool
    username: str | None = None
    password: str | None = None
    source: str = "global"


def compute_order_summary(payment: "Payments") -> str:
    """Pre-render payment products into an HTML summary for custom templates.

    Returns a ``<br>``-joined HTML string with each product line showing
    the product name, attendee name, and price.
    """
    lines: list[str] = []
    for ps in payment.products_snapshot:
        attendee_name = ps.attendee.name if ps.attendee else "N/A"
        currency = ps.product_currency or payment.currency or "USD"
        symbol = CURRENCY_SYMBOLS.get(currency)
        price = f"{float(ps.product_price):.2f}"
        display_price = f"{symbol}{price}" if symbol else f"{price} {currency}"
        lines.append(
            f"<strong>{ps.product_name}</strong> ({attendee_name}) — {display_price}"
        )
    return "<br>".join(lines)


def _enrich_with_popup_data(
    context: dict[str, Any], popup_id: uuid.UUID, db_session: Session
) -> dict[str, Any]:
    """Add popup fields to context with popup_ prefix (skip if already present)."""
    from app.api.popup.crud import popups_crud

    popup = popups_crud.get(db_session, popup_id)
    if not popup:
        return context

    enriched = dict(context)
    popup_fields: dict[str, Any] = {
        "popup_name": popup.name,
        "popup_image_url": popup.image_url,
        "popup_icon_url": popup.icon_url,
        "popup_web_url": popup.web_url,
        "popup_blog_url": popup.blog_url,
        "popup_twitter_url": popup.twitter_url,
        "popup_start_date": popup.start_date.strftime("%B %d, %Y")
        if popup.start_date
        else None,
        "popup_end_date": popup.end_date.strftime("%B %d, %Y")
        if popup.end_date
        else None,
    }

    # Build popup-specific URLs from tenant (respects active custom domain)
    from app.api.tenant.models import Tenants
    from app.api.tenant.utils import get_portal_url

    tenant = db_session.get(Tenants, popup.tenant_id)
    if tenant:
        portal_base = get_portal_url(tenant).rstrip("/")
        popup_fields["portal_url"] = portal_base
        popup_fields["passes_url"] = f"{portal_base}/portal/{popup.slug}/passes"

    for key, value in popup_fields.items():
        if key not in enriched:
            enriched[key] = value

    return enriched


class EmailService:
    def __init__(self) -> None:
        template_dir = Path("app/templates/emails")
        self.template_env = Environment(
            loader=FileSystemLoader(str(template_dir)),
            autoescape=True,
            undefined=SilentUndefined,
        )

        self.template_env.globals.update(
            {
                "project_name": settings.PROJECT_NAME,
                "current_year": datetime.datetime.now().year,
            }
        )

    def render_custom_template(
        self, html_content: str, context: Mapping[str, Any]
    ) -> str:
        """Render user-provided HTML template with sandboxed Jinja2.

        Uses SandboxedEnvironment to prevent SSTI attacks.
        """
        try:
            env = SandboxedEnvironment(undefined=SilentUndefined)
            env.globals.update(
                {
                    "project_name": settings.PROJECT_NAME,
                    "current_year": datetime.datetime.now().year,
                }
            )
            template = env.from_string(html_content)
            html = template.render(**context)
            return transform(html)
        except Exception as e:
            logger.error(f"Error rendering custom template: {e}")
            raise

    def render_preview_template(
        self, html_content: str, context: Mapping[str, Any]
    ) -> str:
        """Render user-provided HTML for live preview.

        Uses _PreservingUndefined so that variables without a value render
        as ``{{ variable_name }}`` instead of raising an error.
        """
        from app.services.email.templates import PreservingUndefined

        try:
            env = SandboxedEnvironment(undefined=PreservingUndefined)
            env.globals.update(
                {
                    "project_name": settings.PROJECT_NAME,
                    "current_year": datetime.datetime.now().year,
                }
            )
            template = env.from_string(html_content)
            html = template.render(**context)
            return transform(html)
        except Exception as e:
            logger.error(f"Error rendering preview template: {e}")
            raise

    def render_with_fallback(
        self,
        template_type: EmailTemplateType | str,
        context: Mapping[str, Any],
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        tenant_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> tuple[str, str | None]:
        """Render email using DB-stored custom template or file-based fallback.

        Every type has exactly ONE tier that owns it, decided by
        `get_template_scope` — there is no chain between tiers. Mails a
        sale produces belong to the flow that made the sale; mails a
        gathering produces belong to the gathering; login codes belong to
        the tenant. A missing row in the owning tier means the template
        shipped with the product, and never someone else's customization.

        Slice 6 collapsed the old flow -> popup -> tenant chain by deleting
        the popup tier outright. That silently stopped 16 of 19
        popup-scoped types resolving anything at all, because their senders
        never had a `sales_flow_id` to give. The tier is back, but as the
        owner of the types that genuinely have no flow rather than as a
        fallback for the ones that do.

        A custom template row that FAILS to render (bad Jinja syntax,
        SSTI-sandbox violation, etc.) falls through to the shipped file
        template instead of raising and blocking the send outright — a
        broken customization must never take down the transactional email
        itself. The error is logged with the offending template's id so an
        operator can find and fix it; the file template is the final
        backstop and is expected to always render.

        Returns:
            Tuple of (rendered_html, custom_subject_or_none)
        """
        template_type_enum = coerce_email_template_type(template_type)
        template_scope = get_template_scope(template_type_enum)

        custom = None
        if db_session:
            from app.api.email_template.crud import email_template_crud

            if template_scope == TemplateScope.FLOW and sales_flow_id:
                custom = email_template_crud.get_active_flow_template(
                    db_session, sales_flow_id, template_type_enum.value
                )
            elif template_scope == TemplateScope.POPUP and popup_id:
                custom = email_template_crud.get_active_popup_template(
                    db_session, popup_id, template_type_enum.value
                )
            elif template_scope == TemplateScope.TENANT and tenant_id:
                custom = email_template_crud.get_active_tenant_template(
                    db_session, tenant_id, template_type_enum.value
                )

        if custom:
            try:
                return self._render_custom(custom, context)
            except Exception:
                logger.error(
                    "Custom template {} ({}) failed to render, "
                    "falling back to the template shipped with the product",
                    custom.id,
                    template_scope,
                )

        # Fallback to the template shipped with the product
        file_path = TEMPLATE_TYPE_TO_FILE.get(template_type_enum)
        if not file_path:
            raise ValueError(f"No file mapping for template type: {template_type_enum}")

        rendered_html = self.render_template(file_path, context)
        return rendered_html, None

    def _render_custom(
        self, custom: "EmailTemplates", context: Mapping[str, Any]
    ) -> tuple[str, str | None]:
        """Render a DB-stored custom template's HTML and (optional) subject.

        Shared by both tiers `render_with_fallback` tries (flow and
        tenant) — extracted from a duplicated block (sdd/sales-flows
        slice 10 review follow-up). Pure refactor: identical output to the
        inlined version it replaces.
        """
        rendered_html = self.render_custom_template(custom.html_content, context)
        rendered_subject = None
        if custom.subject:
            env = SandboxedEnvironment(undefined=SilentUndefined)
            rendered_subject = env.from_string(custom.subject).render(**context)
        return rendered_html, rendered_subject

    def render_template(self, template_name: str, context: Mapping[str, Any]) -> str:
        """
        Render an email template with the given context.

        Args:
            template_name: Name of the template file (e.g., 'transactional/welcome.html')
            context: Dictionary of variables to pass to the template

        Returns:
            Rendered HTML with inlined CSS

        Raises:
            TemplateNotFound: If the template doesn't exist
        """
        try:
            template = self.template_env.get_template(template_name)
            html = template.render(**context)

            # Inline CSS for better email client compatibility
            return transform(html)
        except TemplateNotFound:
            logger.error(f"Email template not found: {template_name}")
            raise
        except Exception as e:
            logger.error(f"Error rendering email template {template_name}: {e}")
            raise

    def _resolve_smtp_config(
        self,
        tenant_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> SMTPDeliveryConfig | None:
        if tenant_id and db_session:
            from app.api.tenant.models import Tenants
            from app.utils.encryption import decrypt

            tenant = db_session.get(Tenants, tenant_id)
            if tenant and tenant.smtp_host:
                if bool(tenant.smtp_user) != bool(tenant.smtp_password_encrypted):
                    logger.error(
                        f"Tenant SMTP config is incomplete for tenant {tenant_id}"
                    )
                    return None

                password = None
                if tenant.smtp_password_encrypted:
                    try:
                        password = decrypt(tenant.smtp_password_encrypted)
                    except Exception as e:
                        logger.error(
                            f"Failed to decrypt tenant SMTP password for tenant {tenant_id}: {e}"
                        )
                        return None

                return SMTPDeliveryConfig(
                    hostname=tenant.smtp_host,
                    port=tenant.smtp_port or 587,
                    start_tls=True if tenant.smtp_tls is None else tenant.smtp_tls,
                    use_tls=False if tenant.smtp_ssl is None else tenant.smtp_ssl,
                    username=tenant.smtp_user,
                    password=password,
                    source="tenant",
                )

        if not settings.SMTP_HOST:
            return None

        return SMTPDeliveryConfig(
            hostname=settings.SMTP_HOST,
            port=settings.SMTP_PORT,
            start_tls=settings.SMTP_TLS,
            use_tls=settings.SMTP_SSL,
            username=settings.SMTP_USER if settings.SMTP_USER else None,
            password=settings.SMTP_PASSWORD if settings.SMTP_PASSWORD else None,
        )

    def _resolve_tenant_id_from_popup(
        self,
        popup_id: uuid.UUID | None,
        db_session: Session | None,
    ) -> uuid.UUID | None:
        if not popup_id or not db_session:
            return None

        from app.api.popup.models import Popups

        popup = db_session.get(Popups, popup_id)
        return popup.tenant_id if popup else None

    async def send_email(
        self,
        to: str | list[str],
        subject: str,
        html_content: str,
        text_content: str | None = None,
        from_address: str | None = None,
        from_name: str | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
        ical_method: str = "REQUEST",
        tenant_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        template_type: EmailTemplateType | str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        application_id: uuid.UUID | None = None,
        payment_id: uuid.UUID | None = None,
        human_id: uuid.UUID | None = None,
    ) -> bool:
        """Send an email via SMTP and record the attempt in ``email_logs``.

        Delivery is delegated to ``_deliver_smtp``; the outcome (sent/failed)
        is then written to the append-only email log via ``_record_email_log``.
        The log context params (``template_type``, ``popup_id`` and the entity
        ids) drive that record and default to ``None`` for callers that don't
        need logging. See ``_deliver_smtp`` for the delivery argument reference.

        Returns:
            True if email was sent successfully, False otherwise
        """
        success, error = await self._deliver_smtp(
            to=to,
            subject=subject,
            html_content=html_content,
            text_content=text_content,
            from_address=from_address,
            from_name=from_name,
            attachments=attachments,
            ical_body=ical_body,
            ical_method=ical_method,
            tenant_id=tenant_id,
            db_session=db_session,
        )

        self._record_email_log(
            tenant_id=tenant_id,
            to=to,
            subject=subject,
            success=success,
            error=error,
            template_type=template_type,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            application_id=application_id,
            payment_id=payment_id,
            human_id=human_id,
        )

        return success

    def _record_email_log(
        self,
        *,
        tenant_id: uuid.UUID | None,
        to: str | list[str],
        subject: str | None,
        success: bool,
        error: str | None,
        template_type: EmailTemplateType | str | None,
        popup_id: uuid.UUID | None,
        sales_flow_id: uuid.UUID | None = None,
        application_id: uuid.UUID | None,
        payment_id: uuid.UUID | None,
        human_id: uuid.UUID | None,
    ) -> None:
        """Append the send outcome to ``email_logs`` in an isolated session.

        Runs on the privileged engine (RLS bypass) and commits on its own, so
        the audit row is durable regardless of the caller's transaction and
        never entangles with it. Best effort: a logging failure is swallowed so
        it can never change the email result. Skipped when there is no tenant
        or template context to attribute the row to (e.g. global trial emails).
        """
        if tenant_id is None or template_type is None:
            return

        recipient = to[0] if isinstance(to, list) else to
        if not recipient:
            return

        try:
            from sqlmodel import Session

            from app.api.email_log.crud import email_logs_crud
            from app.api.email_log.schemas import EmailLogStatus
            from app.core.db import engine

            status = EmailLogStatus.SENT if success else EmailLogStatus.FAILED
            with Session(engine) as log_session:
                email_logs_crud.create(
                    log_session,
                    tenant_id=tenant_id,
                    template_type=str(template_type),
                    to_email=recipient,
                    status=status,
                    popup_id=popup_id,
                    sales_flow_id=sales_flow_id,
                    application_id=application_id,
                    payment_id=payment_id,
                    human_id=human_id,
                    subject=subject,
                    error=error,
                )
                log_session.commit()
        except Exception as e:
            logger.error(f"Failed to record email log: {e}")

    async def _deliver_smtp(
        self,
        to: str | list[str],
        subject: str,
        html_content: str,
        text_content: str | None = None,
        from_address: str | None = None,
        from_name: str | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
        ical_method: str = "REQUEST",
        tenant_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> tuple[bool, str | None]:
        """
        Deliver an email via SMTP.

        Args:
            to: Recipient email address(es)
            subject: Email subject line
            html_content: HTML content of the email
            text_content: Optional plain text version
            from_address: Override default from address (tenant-specific)
            from_name: Override default from name (tenant-specific)
            attachments: Optional list of file attachments
            ical_body: Optional iTIP calendar body. When provided, embedded
                as an inline ``text/calendar; method=...`` MIME part so Gmail
                and other clients treat the email as a calendar invitation.
            ical_method: iTIP method for the calendar part (REQUEST / CANCEL).

        Returns:
            Tuple of (success, error_detail); error_detail is None on success.
        """
        try:
            smtp_config = self._resolve_smtp_config(tenant_id, db_session)
            if not smtp_config:
                msg = "No SMTP configuration available for email delivery"
                logger.error(msg)
                return False, msg

            # Use tenant-specific email config or fall back to global settings
            sender_email = from_address or settings.SENDER_EMAIL
            sender_name = from_name or settings.SENDER_NAME

            if not sender_email:
                msg = "No from address configured (neither tenant nor global)"
                logger.error(msg)
                return False, msg

            # Build the text/html alternative part. When we have an iTIP body
            # we also embed it as a peer alternative; Gmail/Apple Mail pick it
            # up and render the invitation card inline.
            alt_part = MIMEMultipart("alternative")
            if text_content:
                alt_part.attach(MIMEText(text_content, "plain"))
            alt_part.attach(MIMEText(html_content, "html"))
            if ical_body:
                method = ical_method.upper()
                ical_part = MIMEText(ical_body, "calendar", "utf-8")
                # MIMEText forces Content-Type = text/calendar; charset=utf-8.
                # Replace it with the RFC 5546 flavour that iTIP requires so
                # Gmail/Apple Mail parse the REQUEST vs. treating it as an
                # .ics attachment.
                del ical_part["Content-Type"]
                ical_part.add_header(
                    "Content-Type",
                    "text/calendar",
                    charset="utf-8",
                    method=method,
                )
                alt_part.attach(ical_part)

            # If there are attachments, wrap in a mixed container
            if attachments:
                message = MIMEMultipart("mixed")
                message.attach(alt_part)
                for att in attachments:
                    maintype, _, subtype = att.mime_type.partition("/")
                    part = MIMEBase(maintype, subtype or "octet-stream")
                    part.set_payload(att.content)
                    encoders.encode_base64(part)
                    part.add_header(
                        "Content-Disposition",
                        "attachment",
                        filename=att.filename,
                    )
                    message.attach(part)
            else:
                message = alt_part

            message["Subject"] = subject
            message["From"] = f"{sender_name} <{sender_email}>"

            # Handle multiple recipients
            if isinstance(to, list):
                message["To"] = ", ".join(to)
                recipients = to
            else:
                message["To"] = to
                recipients = [to]

            smtp_kwargs: dict[str, Any] = {
                "hostname": smtp_config.hostname,
                "port": smtp_config.port,
                "start_tls": smtp_config.start_tls,
                "use_tls": smtp_config.use_tls,
            }

            if smtp_config.username and smtp_config.password:
                smtp_kwargs["username"] = smtp_config.username
                smtp_kwargs["password"] = smtp_config.password

            await aiosmtplib.send(message, **smtp_kwargs)

            logger.info(
                "Email sent successfully to recipient {} via {} SMTP",
                recipient_ref(recipients),
                smtp_config.source,
            )
            return True, None

        except aiosmtplib.SMTPException as e:
            logger.error(
                "SMTP error sending email to recipient {}: {}",
                recipient_ref(to),
                _smtp_error_summary(e),
            )
            return False, str(e)
        except Exception as e:
            logger.error(
                "Unexpected error sending email to recipient {}: {}",
                recipient_ref(to),
                _smtp_error_summary(e),
            )
            return False, str(e)

    async def send_template_email(
        self,
        to: str | list[str],
        subject: str,
        template_name: str,
        context: Mapping[str, Any],
        text_content: str | None = None,
        from_address: str | None = None,
        from_name: str | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
        ical_method: str = "REQUEST",
        tenant_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Render and send a templated email. See ``send_email`` for args."""
        try:
            html_content = self.render_template(template_name, context)
            return await self.send_email(
                to=to,
                subject=subject,
                html_content=html_content,
                text_content=text_content,
                from_address=from_address,
                from_name=from_name,
                attachments=attachments,
                ical_body=ical_body,
                ical_method=ical_method,
                tenant_id=tenant_id,
                db_session=db_session,
            )

        except Exception as e:
            logger.error(
                "Error sending template email to recipient {}: {}",
                recipient_ref(to),
                _smtp_error_summary(e),
            )
            return False

    async def send_login_code_user(
        self,
        to: str,
        subject: str,
        context: LoginCodeUserContext,
        tenant_id: uuid.UUID | None = None,
        from_address: str | None = None,
        from_name: str | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send login code email to backoffice user."""
        return await self.send_template_email(
            to=to,
            subject=subject,
            template_name=EmailTemplates.LOGIN_CODE_USER,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            tenant_id=tenant_id,
            db_session=db_session,
        )

    async def send_login_code_human(
        self,
        to: str,
        subject: str,
        context: LoginCodeHumanContext,
        tenant_id: uuid.UUID | None = None,
        from_address: str | None = None,
        from_name: str | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send login code email to portal user (human)."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.LOGIN_CODE_HUMAN,
            template_name=EmailTemplates.LOGIN_CODE_HUMAN,
            context=context.model_dump(exclude_none=True),
            tenant_id=tenant_id,
            from_address=from_address,
            from_name=from_name,
            db_session=db_session,
        )

    async def send_trial_welcome(
        self,
        to: str,
        subject: str,
        context: TrialWelcomeContext,
        db_session: Session | None = None,
    ) -> bool:
        """Send the trial welcome email (onboarding checklist).

        Always delivered via the global SMTP fallback — the freshly created
        trial tenant has no SMTP of its own.
        """
        return await self.send_template_email(
            to=to,
            subject=subject,
            template_name=EmailTemplates.TRIAL_WELCOME,
            context=context.model_dump(exclude_none=True),
            db_session=db_session,
        )

    async def send_trial_reminder(
        self,
        to: str,
        subject: str,
        context: TrialReminderContext,
        db_session: Session | None = None,
    ) -> bool:
        """Send the '2 days left' trial reminder email (global SMTP)."""
        return await self.send_template_email(
            to=to,
            subject=subject,
            template_name=EmailTemplates.TRIAL_REMINDER,
            context=context.model_dump(exclude_none=True),
            db_session=db_session,
        )

    async def send_trial_ended(
        self,
        to: str,
        subject: str,
        context: TrialEndedContext,
        db_session: Session | None = None,
    ) -> bool:
        """Send the trial-ended notice when a tenant is suspended (global SMTP)."""
        return await self.send_template_email(
            to=to,
            subject=subject,
            template_name=EmailTemplates.TRIAL_ENDED,
            context=context.model_dump(exclude_none=True),
            db_session=db_session,
        )

    async def send_payment_approval_needs_review(
        self,
        to: str,
        subject: str,
        context: PaymentApprovalNeedsReviewContext,
        db_session: Session | None = None,
    ) -> bool:
        """Alert a platform superadmin about a late provider approval.

        Internal, platform-level notice: always delivered via the global SMTP
        fallback rather than the tenant's own SMTP.
        """
        return await self.send_template_email(
            to=to,
            subject=subject,
            template_name=EmailTemplates.PAYMENT_APPROVAL_NEEDS_REVIEW,
            context=context.model_dump(exclude_none=True),
            db_session=db_session,
        )

    async def send_application_received(
        self,
        to: str,
        subject: str,
        context: ApplicationReceivedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        tenant_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send application received confirmation email."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.APPLICATION_RECEIVED,
            template_name=EmailTemplates.APPLICATION_RECEIVED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
        )

    async def send_application_accepted(
        self,
        to: str,
        subject: str,
        context: ApplicationAcceptedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send application accepted email."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.APPLICATION_ACCEPTED,
            template_name=EmailTemplates.APPLICATION_ACCEPTED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
        )

    async def send_application_rejected(
        self,
        to: str,
        subject: str,
        context: ApplicationRejectedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send application rejected email."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.APPLICATION_REJECTED,
            template_name=EmailTemplates.APPLICATION_REJECTED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
        )

    async def send_application_accepted_with_discount(
        self,
        to: str,
        subject: str,
        context: ApplicationAcceptedWithDiscountContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send application accepted email with scholarship discount (no cash incentive)."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.APPLICATION_ACCEPTED_WITH_DISCOUNT,
            template_name=EmailTemplates.APPLICATION_ACCEPTED_WITH_DISCOUNT,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
        )

    async def send_application_accepted_with_incentive(
        self,
        to: str,
        subject: str,
        context: ApplicationAcceptedWithIncentiveContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send application accepted email with scholarship discount and cash incentive grant."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.APPLICATION_ACCEPTED_WITH_INCENTIVE,
            template_name=EmailTemplates.APPLICATION_ACCEPTED_WITH_INCENTIVE,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
        )

    async def send_application_accepted_scholarship_rejected(
        self,
        to: str,
        subject: str,
        context: ApplicationAcceptedScholarshipRejectedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send application accepted email when scholarship request was not approved."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.APPLICATION_ACCEPTED_SCHOLARSHIP_REJECTED,
            template_name=EmailTemplates.APPLICATION_ACCEPTED_SCHOLARSHIP_REJECTED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
        )

    async def send_payment_confirmed(
        self,
        to: str,
        subject: str,
        context: PaymentConfirmedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        attachments: list[EmailAttachment] | None = None,
    ) -> bool:
        """Send payment confirmed email."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.PAYMENT_CONFIRMED,
            template_name=EmailTemplates.PAYMENT_CONFIRMED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
            attachments=attachments,
        )

    # sdd/sales-flows slice 10 boundary: only the three reminder methods below
    # (`send_abandoned_cart`, `send_purchase_reminder`,
    # `send_abandoned_application`) thread `sales_flow_id` through to
    # `render_with_fallback`/`_record_email_log` — that's the reminder
    # dispatcher's own flow-tier scope (`reminder_dispatch.py`), not a
    # partial rollout. The other ~15 email types on this service (payment
    # confirmations, application lifecycle, check-in, etc.) intentionally
    # keep their pre-slice-10 signatures; the flow-tier resolution machinery
    # in `render_with_fallback`/`_send_with_fallback`/`send_email` is generic
    # and any future caller can pass `sales_flow_id` when it gets a consumer.
    async def send_abandoned_cart(
        self,
        to: str,
        subject: str,
        context: AbandonedCartContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        application_id: uuid.UUID | None = None,
        payment_id: uuid.UUID | None = None,
        human_id: uuid.UUID | None = None,
    ) -> bool:
        """Send abandoned cart email."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.ABANDONED_CART,
            template_name=EmailTemplates.ABANDONED_CART,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
            application_id=application_id,
            payment_id=payment_id,
            human_id=human_id,
        )

    async def send_purchase_reminder(
        self,
        to: str,
        subject: str,
        context: PurchaseReminderContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        application_id: uuid.UUID | None = None,
        human_id: uuid.UUID | None = None,
    ) -> bool:
        """Send purchase reminder email to an accepted applicant."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.PURCHASE_REMINDER,
            template_name=EmailTemplates.PURCHASE_REMINDER,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
            application_id=application_id,
            human_id=human_id,
        )

    async def send_abandoned_application(
        self,
        to: str,
        subject: str,
        context: AbandonedApplicationContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        application_id: uuid.UUID | None = None,
        human_id: uuid.UUID | None = None,
    ) -> bool:
        """Send abandoned application email to nudge a draft application."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.ABANDONED_APPLICATION,
            template_name=EmailTemplates.ABANDONED_APPLICATION,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
            application_id=application_id,
            human_id=human_id,
        )

    async def send_edit_passes_confirmed(
        self,
        to: str,
        subject: str,
        context: EditPassesConfirmedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send pass modification confirmed email."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EDIT_PASSES_CONFIRMED,
            template_name=EmailTemplates.EDIT_PASSES_CONFIRMED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            sales_flow_id=sales_flow_id,
            db_session=db_session,
        )

    async def send_event_host_message(
        self,
        to: str,
        subject: str,
        context: EventHostMessageContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        from markupsafe import escape

        # Custom templates do not autoescape. Markup avoids double-escaping in
        # the default template while keeping host-controlled text inert in both.
        values = {key: escape(value) for key, value in context.model_dump().items()}
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EVENT_HOST_MESSAGE,
            template_name=EmailTemplates.EVENT_HOST_MESSAGE,
            context=values,
            popup_id=popup_id,
            db_session=db_session,
            from_address=from_address,
            from_name=from_name,
        )

    async def send_event_invitation(
        self,
        to: str,
        subject: str,
        context: EventInvitationContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
        ical_method: str = "REQUEST",
    ) -> bool:
        """Send event invitation email with optional inline iTIP body."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EVENT_INVITATION,
            template_name=EmailTemplates.EVENT_INVITATION,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            db_session=db_session,
            attachments=attachments,
            ical_body=ical_body,
            ical_method=ical_method,
        )

    async def send_event_updated(
        self,
        to: str,
        subject: str,
        context: EventUpdatedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
    ) -> bool:
        """Send event update notification with optional inline iTIP body."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EVENT_UPDATED,
            template_name=EmailTemplates.EVENT_UPDATED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            db_session=db_session,
            attachments=attachments,
            ical_body=ical_body,
            ical_method="REQUEST",
        )

    async def send_event_cancelled(
        self,
        to: str,
        subject: str,
        context: EventCancelledContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
    ) -> bool:
        """Send event cancellation notice with optional inline iTIP body."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EVENT_CANCELLED,
            template_name=EmailTemplates.EVENT_CANCELLED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            db_session=db_session,
            attachments=attachments,
            ical_body=ical_body,
            ical_method="CANCEL",
        )

    async def send_event_rsvp_cancelled(
        self,
        to: str,
        subject: str,
        context: EventRsvpCancelledContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
    ) -> bool:
        """Send a self-service RSVP cancellation confirmation.

        The recipient cancelled their own registration, so this carries the
        iTIP CANCEL body to drop the entry from their calendar while the copy
        makes clear the event itself was not cancelled.
        """
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EVENT_RSVP_CANCELLED,
            template_name=EmailTemplates.EVENT_RSVP_CANCELLED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            db_session=db_session,
            attachments=attachments,
            ical_body=ical_body,
            ical_method="CANCEL",
        )

    async def send_event_approval_approved(
        self,
        to: str,
        subject: str,
        context: EventApprovalApprovedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send event approved email to the event creator."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EVENT_APPROVAL_APPROVED,
            template_name=EmailTemplates.EVENT_APPROVAL_APPROVED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            db_session=db_session,
        )

    async def send_event_approval_rejected(
        self,
        to: str,
        subject: str,
        context: EventApprovalRejectedContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send event rejected email to the event creator."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.EVENT_APPROVAL_REJECTED,
            template_name=EmailTemplates.EVENT_APPROVAL_REJECTED,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            db_session=db_session,
        )

    async def send_check_in_pass(
        self,
        to: str,
        subject: str,
        context: CheckInPassContext,
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        db_session: Session | None = None,
    ) -> bool:
        """Send the scheduled check-in pass email (with check-in QR codes)."""
        return await self._send_with_fallback(
            to=to,
            subject=subject,
            template_type=EmailTemplateType.CHECK_IN_PASS,
            template_name=EmailTemplates.CHECK_IN_PASS,
            context=context.model_dump(exclude_none=True),
            from_address=from_address,
            from_name=from_name,
            popup_id=popup_id,
            db_session=db_session,
        )

    async def _send_with_fallback(
        self,
        to: str,
        subject: str,
        template_type: EmailTemplateType,
        template_name: str,
        context: Mapping[str, Any],
        from_address: str | None = None,
        from_name: str | None = None,
        popup_id: uuid.UUID | None = None,
        sales_flow_id: uuid.UUID | None = None,
        tenant_id: uuid.UUID | None = None,
        db_session: Session | None = None,
        attachments: list[EmailAttachment] | None = None,
        ical_body: str | None = None,
        ical_method: str = "REQUEST",
        application_id: uuid.UUID | None = None,
        payment_id: uuid.UUID | None = None,
        human_id: uuid.UUID | None = None,
    ) -> bool:
        """Send email using DB custom template if available, else file-based fallback."""
        try:
            enriched_context: Mapping[str, Any] = context

            # Keyed on having a popup, not on who owns the template. A
            # flow-scoped mail still needs the gathering's name and
            # branding, and gating this on the scope would have quietly
            # stripped that when the scopes split.
            if popup_id and db_session:
                enriched_context = _enrich_with_popup_data(
                    dict(context), popup_id, db_session
                )
            log_missing_template_variables(template_type, dict(enriched_context))
            resolved_tenant_id = tenant_id or self._resolve_tenant_id_from_popup(
                popup_id, db_session
            )
            rendered_html, custom_subject = self.render_with_fallback(
                template_type,
                enriched_context,
                popup_id=popup_id,
                sales_flow_id=sales_flow_id,
                tenant_id=resolved_tenant_id,
                db_session=db_session,
            )
            final_subject = custom_subject or subject
            return await self.send_email(
                to=to,
                subject=final_subject,
                html_content=rendered_html,
                from_address=from_address,
                from_name=from_name,
                attachments=attachments,
                ical_body=ical_body,
                ical_method=ical_method,
                tenant_id=resolved_tenant_id,
                db_session=db_session,
                template_type=template_type,
                popup_id=popup_id,
                sales_flow_id=sales_flow_id,
                application_id=application_id,
                payment_id=payment_id,
                human_id=human_id,
            )

        except Exception as e:
            logger.error(
                "Error sending email with fallback to recipient {}: {}",
                recipient_ref(to),
                _smtp_error_summary(e),
            )
            return False


# Singleton instance
_email_service: EmailService | None = None


def get_email_service() -> EmailService:
    """
    Get or create the email service singleton.

    Returns:
        EmailService instance
    """
    global _email_service
    if _email_service is None:
        _email_service = EmailService()
    return _email_service
