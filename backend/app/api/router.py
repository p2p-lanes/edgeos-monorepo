from fastapi import APIRouter

from app.api import (
    access,
    accommodation,
    admin_api_key,
    ai_conversation,
    ai_execution,
    api_key,
    application,
    application_review,
    approval_strategy,
    attendee,
    attendee_category,
    audit_log,
    auth,
    badge,
    base_field_config,
    cart,
    checkout,
    coupon,
    custom_export,
    dashboard,
    email_log,
    email_template,
    event,
    event_message,
    event_participant,
    event_settings,
    event_venue,
    form_field,
    form_section,
    google_fonts,
    group,
    human,
    invite,
    outbound_webhook,
    payment,
    popup,
    popup_reviewer,
    product,
    publishable_key,
    sales_flow,
    saved_view,
    task,
    tenant,
    third_party_app,
    ticketing_step,
    track,
    translation,
    trial,
    upload,
    user,
)
from app.api.accommodation.portal_router import (
    portal_router as accommodation_portal_router,
)
from app.api.application.router import portal_router
from app.api.check_in import router as check_in_router
from app.api.group.router import portal_router as group_portal_router
from app.api.simplefi.router import router as simplefi_router
from app.api.third_party_auth.router import router as third_party_auth_router
from app.api.third_party_sso.router import router as third_party_sso_router

api_router = APIRouter()

# Core resources
api_router.include_router(user.router)
api_router.include_router(auth.router)
api_router.include_router(tenant.router)
api_router.include_router(trial.router)
api_router.include_router(human.router)
api_router.include_router(api_key.router)
api_router.include_router(admin_api_key.router)
api_router.include_router(outbound_webhook.router)
api_router.include_router(ai_conversation.router)
api_router.include_router(ai_execution.router)
# Discovery endpoints (whoami / docs / openapi.json) MUST register BEFORE the
# admin CRUD router so the static paths win over the /{id} catch-all on the
# shared /third-party-apps prefix.
api_router.include_router(access.router.router)
api_router.include_router(third_party_app.router)
api_router.include_router(third_party_sso_router)
api_router.include_router(third_party_auth_router)
api_router.include_router(popup.router)
api_router.include_router(attendee_category.router)

# Popup-related resources
api_router.include_router(product.router)
api_router.include_router(accommodation.router)
api_router.include_router(accommodation_portal_router)
api_router.include_router(publishable_key.router)
api_router.include_router(coupon.router)
api_router.include_router(group.router)
api_router.include_router(group_portal_router)
api_router.include_router(sales_flow.router)
api_router.include_router(simplefi_router)
api_router.include_router(invite.router)
api_router.include_router(invite.portal_router)
api_router.include_router(form_section.router)
api_router.include_router(form_field.router)
api_router.include_router(email_template.router)
api_router.include_router(email_log.router)
api_router.include_router(base_field_config.router)
api_router.include_router(ticketing_step.router)
api_router.include_router(saved_view.router)

# Approval system resources (registered before application so static paths
# like /applications/pending-review are matched before /{application_id})
api_router.include_router(approval_strategy.router)
api_router.include_router(popup_reviewer.router)
api_router.include_router(application_review.router)

# Application flow resources
api_router.include_router(application.router)
api_router.include_router(portal_router)
api_router.include_router(attendee.router)
api_router.include_router(audit_log.router)
api_router.include_router(payment.router)
api_router.include_router(cart.router)

# Translations (i18n)
api_router.include_router(translation.router)

# Open-ticketing checkout (public, anonymous)
api_router.include_router(checkout.router)

# Utility resources
api_router.include_router(upload.router)
api_router.include_router(google_fonts.router)

# Events module
api_router.include_router(event.router)
api_router.include_router(event_message.router)
api_router.include_router(event_participant.router)
api_router.include_router(event_venue.router)
api_router.include_router(event_venue.utils_router)
api_router.include_router(event_venue.property_types_router)
api_router.include_router(event_settings.router)
api_router.include_router(track.router)

# Badges (SIM-108)
api_router.include_router(badge.router)
api_router.include_router(badge.styles_router)
api_router.include_router(badge.policies_router)
api_router.include_router(badge.rules_router)

# Task tracker (in-app product task board)
api_router.include_router(task.router)

# Dashboard and custom exports
api_router.include_router(dashboard.router)
api_router.include_router(custom_export.router)

# Ticket events (scan history)
api_router.include_router(check_in_router.router)
