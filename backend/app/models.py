from sqlmodel import SQLModel

# Accommodations (lodging inventory, pricing rules and bookings)
from app.api.accommodation.models import (
    AccommodationBookings,
    AccommodationImageLinks,
    AccommodationImages,
    AccommodationPriceRules,
    AccommodationProperties,
    Accommodations,
    AccommodationUnits,
)
from app.api.accommodation.schemas import (
    AccommodationAvailability,
    AccommodationCreate,
    AccommodationPropertyCreate,
    AccommodationPropertyPublic,
    AccommodationPropertyUpdate,
    AccommodationPublic,
    AccommodationQuote,
    AccommodationUpdate,
)
from app.api.ai_conversation.models import AIConversations, AIConversationUsage
from app.api.ai_execution.models import AIExecutions
from app.api.api_key.models import ApiKeys
from app.api.api_key.schemas import ApiKeyCreate, ApiKeyCreated, ApiKeyPublic

# Application & Attendee models
from app.api.application.models import Applications, ApplicationSnapshots
from app.api.application.schemas import (
    ApplicationCreate,
    ApplicationPublic,
    ApplicationSnapshotPublic,
    ApplicationUpdate,
)
from app.api.application_review.models import ApplicationReviews
from app.api.application_review.schemas import (
    ApplicationReviewCreate,
    ApplicationReviewPublic,
    ReviewDecision,
)
from app.api.approval_strategy.models import ApprovalStrategies
from app.api.approval_strategy.schemas import (
    ApprovalStrategyCreate,
    ApprovalStrategyPublic,
    ApprovalStrategyType,
    ApprovalStrategyUpdate,
)
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.attendee.schemas import AttendeeCreate, AttendeePublic, AttendeeUpdate

# Attendee category (declarative per-flow categories replacing hardcoded enum)
from app.api.attendee_category.models import AttendeeCategories
from app.api.attendee_category.schemas import (
    AttendeeCategoryCreate,
    AttendeeCategoryPublic,
    AttendeeCategoryUpdate,
)

# Audit log (generic admin action history)
from app.api.audit_log.models import AuditLog
from app.api.audit_log.schemas import AuditLogPublic

# Auth
from app.api.auth.pending_human_models import PendingHumans

# Badges (SIM-108)
from app.api.badge.models import (
    BadgeAwards,
    BadgeImages,
    BadgeIssuerPolicies,
    BadgeIssuerPolicyBadges,
    BadgeIssuerPolicyHumans,
    BadgeRules,
    Badges,
    BadgeStyles,
)
from app.api.check_in.models import CheckIn
from app.api.check_in.schemas import CheckInPayload, CheckInPublic
from app.api.coupon.models import Coupons
from app.api.coupon.schemas import CouponCreate, CouponPublic, CouponUpdate

# Email log (append-only dispatch history)
from app.api.email_log.models import EmailLogs
from app.api.email_log.schemas import EmailLogPublic, EmailLogStatus

# Email templates
from app.api.email_template.models import EmailTemplates
from app.api.email_template.schemas import (
    EmailTemplateCreate,
    EmailTemplatePublic,
    EmailTemplateType,
    EmailTemplateUpdate,
)

# Events module
from app.api.event.models import EventHiddenByHuman, EventInvitations, Events
from app.api.event.schemas import EventCreate, EventPublic, EventUpdate
from app.api.event_message.models import EventMessages
from app.api.event_participant.models import EventCheckIns, EventParticipants
from app.api.event_participant.schemas import (
    EventParticipantCreate,
    EventParticipantPublic,
    EventParticipantUpdate,
)
from app.api.event_settings.models import EventSettings
from app.api.event_settings.schemas import (
    EventSettingsCreate,
    EventSettingsPublic,
    EventSettingsUpdate,
)
from app.api.event_venue.models import (
    EventVenues,
    VenueExceptions,
    VenuePhotos,
    VenueProperties,
    VenuePropertyTypes,
    VenueWeeklyHours,
)
from app.api.event_venue.schemas import (
    EventVenueCreate,
    EventVenuePublic,
    EventVenueUpdate,
)
from app.api.form_field.models import FormFields
from app.api.form_field.schemas import FormFieldCreate, FormFieldPublic, FormFieldUpdate

# Form sections & fields
from app.api.form_section.models import FormSections
from app.api.form_section.schemas import (
    FormSectionCreate,
    FormSectionPublic,
    FormSectionUpdate,
)

# Group models
from app.api.group.models import (
    GroupLeaders,
    GroupMembers,
    GroupProducts,
    Groups,
    GroupWhitelistedEmails,
)
from app.api.group.schemas import GroupCreate, GroupPublic, GroupUpdate

# Core models
from app.api.human.models import HumanDirectorySettings, Humans
from app.api.human.schemas import HumanCreate, HumanPublic, HumanUpdate

# Invite and Referral models (groups-rework)
from app.api.invite.models import Invites
from app.api.outbound_webhook.models import OutboundWebhook

# Payment models
from app.api.payment.models import (
    PaymentFormResponseChanges,
    PaymentProducts,
    PaymentRecipients,
    Payments,
)
from app.api.payment.schemas import PaymentCreate, PaymentPublic, PaymentUpdate
from app.api.popup.models import PopupHomePages, Popups
from app.api.popup.schemas import (
    PopupAdmin,
    PopupCreate,
    PopupHomeAdmin,
    PopupHomePublic,
    PopupHomeUpdate,
    PopupPublic,
    PopupUpdate,
)
from app.api.popup_reviewer.models import PopupReviewers
from app.api.popup_reviewer.schemas import (
    PopupReviewerCreate,
    PopupReviewerPublic,
    PopupReviewerUpdate,
)
from app.api.product.models import Products
from app.api.product.schemas import ProductCreate, ProductPublic, ProductUpdate
from app.api.publishable_key.models import PopupPublishableKeys

# Task tracker
from app.api.task.models import Task, TaskAttachment, TaskComment
from app.api.task.schemas import (
    TaskCreate,
    TaskDetailPublic,
    TaskPublic,
    TaskUpdate,
)
from app.api.tenant.credential_models import TenantCredentials
from app.api.tenant.models import Tenants
from app.api.tenant.schemas import TenantCreate, TenantPublic, TenantUpdate
from app.api.third_party_app.models import ThirdPartyApps
from app.api.third_party_auth.models import ThirdPartyGrants, ThirdPartyRefreshTokens
from app.api.third_party_sso.models import (
    PopupThirdPartyApps,
    ThirdPartyAuthorizationCodes,
)

# Ticketing steps
from app.api.ticketing_step.models import TicketingSteps
from app.api.ticketing_step.schemas import (
    TicketingStepCreate,
    TicketingStepPublic,
    TicketingStepUpdate,
)
from app.api.track.models import Tracks
from app.api.track.schemas import TrackCreate, TrackPublic, TrackUpdate
from app.api.translation.models import Translations
from app.api.translation.schemas import TranslationCreate, TranslationPublic

# Self-serve trials
from app.api.trial.models import PendingTrials
from app.api.user.models import Users
from app.api.user.schemas import UserCreate, UserPublic, UserUpdate

__all__ = [
    "ThirdPartyApps",
    "ThirdPartyGrants",
    "ThirdPartyRefreshTokens",
    "PopupThirdPartyApps",
    "ThirdPartyAuthorizationCodes",
    "EventMessages",
    "SQLModel",
    # Accommodations
    "AccommodationProperties",
    "Accommodations",
    "AccommodationUnits",
    "AccommodationPriceRules",
    "AccommodationBookings",
    "AccommodationImages",
    "AccommodationImageLinks",
    "AccommodationCreate",
    "AccommodationUpdate",
    "AccommodationPublic",
    "AccommodationPropertyCreate",
    "AccommodationPropertyUpdate",
    "AccommodationPropertyPublic",
    "AccommodationQuote",
    "AccommodationAvailability",
    # Audit log
    "AuditLog",
    "AuditLogPublic",
    # Attendee categories
    "AttendeeCategories",
    "AttendeeCategoryCreate",
    "AttendeeCategoryPublic",
    "AttendeeCategoryUpdate",
    # AI conversations
    "AIConversations",
    "AIConversationUsage",
    "AIExecutions",
    # API keys
    "ApiKeys",
    "ApiKeyCreate",
    "ApiKeyCreated",
    "ApiKeyPublic",
    # Auth
    "PendingHumans",
    # Self-serve trials
    "PendingTrials",
    # Core models
    "Humans",
    "HumanDirectorySettings",
    "HumanCreate",
    "HumanPublic",
    "HumanUpdate",
    "Popups",
    "PopupAdmin",
    "PopupCreate",
    "PopupHomePages",
    "PopupHomeAdmin",
    "PopupHomePublic",
    "PopupHomeUpdate",
    "PopupPublic",
    "PopupUpdate",
    "TenantCredentials",
    "Tenants",
    "TenantCreate",
    "TenantPublic",
    "TenantUpdate",
    "Users",
    "UserCreate",
    "UserPublic",
    "UserUpdate",
    # Product & Coupon
    "Products",
    "ProductCreate",
    "ProductPublic",
    "ProductUpdate",
    "PopupPublishableKeys",
    "OutboundWebhook",
    "Coupons",
    "CouponCreate",
    "CouponPublic",
    "CouponUpdate",
    # Task tracker
    "Task",
    "TaskAttachment",
    "TaskComment",
    "TaskCreate",
    "TaskUpdate",
    "TaskPublic",
    "TaskDetailPublic",
    # Email log
    "EmailLogs",
    "EmailLogPublic",
    "EmailLogStatus",
    # Email templates
    "EmailTemplates",
    "EmailTemplateCreate",
    "EmailTemplatePublic",
    "EmailTemplateType",
    "EmailTemplateUpdate",
    # Form sections & fields
    "FormSections",
    "FormSectionCreate",
    "FormSectionPublic",
    "FormSectionUpdate",
    "FormFields",
    # Ticketing steps
    "TicketingSteps",
    "TicketingStepCreate",
    "TicketingStepPublic",
    "TicketingStepUpdate",
    "FormFieldCreate",
    "FormFieldPublic",
    "FormFieldUpdate",
    # Groups
    "Groups",
    "GroupLeaders",
    "GroupMembers",
    "GroupProducts",
    "GroupWhitelistedEmails",
    "GroupCreate",
    "GroupPublic",
    "GroupUpdate",
    # Access links (groups-rework)
    "Invites",
    # Application & Attendee
    "Applications",
    "ApplicationSnapshots",
    "ApplicationCreate",
    "ApplicationPublic",
    "ApplicationSnapshotPublic",
    "ApplicationUpdate",
    "Attendees",
    "AttendeeProducts",
    "AttendeeCreate",
    "AttendeePublic",
    "AttendeeUpdate",
    # Check-ins
    "CheckIn",
    "CheckInPayload",
    "CheckInPublic",
    # Payments
    "Payments",
    "PaymentProducts",
    "PaymentRecipients",
    "PaymentCreate",
    "PaymentPublic",
    "PaymentFormResponseChanges",
    "PaymentUpdate",
    # Approval system
    "ApprovalStrategies",
    "ApprovalStrategyCreate",
    "ApprovalStrategyPublic",
    "ApprovalStrategyType",
    "ApprovalStrategyUpdate",
    "PopupReviewers",
    "PopupReviewerCreate",
    "PopupReviewerPublic",
    "PopupReviewerUpdate",
    "ApplicationReviews",
    "ApplicationReviewCreate",
    "ApplicationReviewPublic",
    "ReviewDecision",
    # Events module
    "Events",
    "EventHiddenByHuman",
    "EventInvitations",
    "EventCreate",
    "EventPublic",
    "EventUpdate",
    "EventCheckIns",
    "EventParticipants",
    "EventParticipantCreate",
    "EventParticipantPublic",
    "EventParticipantUpdate",
    "EventVenues",
    "VenueExceptions",
    "VenuePhotos",
    "VenueProperties",
    "VenuePropertyTypes",
    "VenueWeeklyHours",
    "EventVenueCreate",
    "EventVenuePublic",
    "EventVenueUpdate",
    "EventSettings",
    "EventSettingsCreate",
    "EventSettingsPublic",
    "EventSettingsUpdate",
    "BadgeAwards",
    "BadgeImages",
    "BadgeIssuerPolicies",
    "BadgeIssuerPolicyBadges",
    "BadgeIssuerPolicyHumans",
    "BadgeRules",
    "Badges",
    "BadgeStyles",
    "Tracks",
    "TrackCreate",
    "TrackPublic",
    "TrackUpdate",
    # Translations
    "Translations",
    "TranslationCreate",
    "TranslationPublic",
]
