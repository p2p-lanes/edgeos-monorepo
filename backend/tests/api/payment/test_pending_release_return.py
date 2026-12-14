"""Release-on-return of a PENDING payment.

Endpoints: POST /checkout/{slug}/{flow}/pending/release (anonymous, cart
continuity proof) and POST /payments/my/pending/release (authenticated).
Both CRUD entry points are thin wrappers around ``_supersede_located_pending``;
the CRUD-level tests below cover only what the endpoints cannot reach (the
feature flag, lock contention, stale payment objects and redirect building).
The 409/502 core branches on the authenticated wrapper are covered in
test_pending_hold_pr2.py.
"""

import uuid
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.payment.crud import payments_crud
from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentStatus
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants
from app.core.config import settings as app_settings
from app.core.security import create_access_token
from app.services.simplefi.client import CancelOutcome
from tests._flow_helpers import provision_default_flow, set_open_checkout_landing
from tests.api.payment._pending_hold_helpers import (
    cancel_client,
    fresh_coupon_uses,
    fresh_payment_status,
    make_application,
    make_coupon,
    make_human,
    make_pending_payment,
    make_popup,
)

SIGNING_SECRET = "test-signing-secret-for-return-release-tests"
SIMPLEFI_FACTORY = "app.services.simplefi.get_simplefi_client"


def _popup(db: Session, tenant: Tenants, slug_prefix: str, **kwargs) -> Popups:
    """A direct-sale popup whose default flow is provisioned up front, before
    any coupon fixture adds an application flow."""
    popup = make_popup(
        db, tenant, slug_prefix=slug_prefix, signing_secret=SIGNING_SECRET, **kwargs
    )
    provision_default_flow(db, popup, sale_type=popup.sale_type)
    return popup


def _pending(db: Session, tenant: Tenants, popup: Popups, **kwargs) -> Payments:
    return make_pending_payment(db, tenant, popup, with_default_flow=True, **kwargs)


def _proof(valid: bool):
    return patch.object(
        payments_crud, "_validate_cart_continuity_proof", return_value=valid
    )


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6]}@example.com"


# ---------------------------------------------------------------------------
# POST /checkout/{slug}/{flow}/pending/release (anonymous)
# ---------------------------------------------------------------------------


class TestReleasePendingOpenEndpoint:
    @staticmethod
    def _post(client: TestClient, db: Session, popup: Popups, email: str, sig: str):
        flow_slug = provision_default_flow(db, popup, sale_type=popup.sale_type).slug
        return client.post(
            f"/api/v1/checkout/{popup.slug}/{flow_slug}/pending/release",
            json={"email": email, "cid": str(uuid.uuid4()), "sig": sig},
            headers={"X-Tenant-Id": str(popup.tenant_id)},
        )

    def test_valid_proof_cancels_pending_and_releases_holds(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "ep01", commit=True)
        email = _email("ep01")
        coupon = make_coupon(db, popup, current_uses=3)
        prior = _pending(db, tenant_a, popup, coupon=coupon, buyer_email=email)

        with _proof(True), patch(SIMPLEFI_FACTORY, return_value=cancel_client()):
            resp = self._post(client, db, popup, email, "valid-sig")

        assert resp.status_code == 200
        assert resp.json() == {"released": True}
        assert fresh_payment_status(db, prior.id) == PaymentStatus.CANCELLED.value
        assert fresh_coupon_uses(db, coupon.id) == 2

    def test_invalid_proof_is_a_silent_noop(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """Invalid proof with a pending payment: same body as every other
        no-op, no provider call, holds intact (enumeration-safe)."""
        popup = _popup(db, tenant_a, "ep02", commit=True)
        email = _email("ep02")
        coupon = make_coupon(db, popup, current_uses=2)
        prior = _pending(db, tenant_a, popup, coupon=coupon, buyer_email=email)

        with _proof(False), patch(SIMPLEFI_FACTORY) as factory:
            resp = self._post(client, db, popup, email, "bad-sig")
            factory.assert_not_called()

        assert resp.status_code == 200
        assert resp.text == '{"released":false}'
        assert fresh_payment_status(db, prior.id) == PaymentStatus.PENDING.value
        assert fresh_coupon_uses(db, coupon.id) == 2

    def test_valid_proof_without_pending_is_a_silent_noop(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "ep03", commit=True)

        with _proof(True), patch(SIMPLEFI_FACTORY) as factory:
            resp = self._post(client, db, popup, _email("ep03"), "valid-sig")
            factory.assert_not_called()

        assert resp.status_code == 200
        assert resp.text == '{"released":false}'

    def test_already_approved_race_returns_409_without_payment_id(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "ep04", commit=True)
        email = _email("ep04")
        prior = _pending(db, tenant_a, popup, buyer_email=email)

        reconcile = MagicMock()
        with (
            _proof(True),
            patch(
                SIMPLEFI_FACTORY,
                return_value=cancel_client(CancelOutcome.ALREADY_APPROVED),
            ),
            patch.object(payments_crud, "_reconcile_approved", reconcile),
        ):
            resp = self._post(client, db, popup, email, "valid-sig")

        assert reconcile.call_count == 1
        assert reconcile.call_args.args[1].id == prior.id
        assert resp.status_code == 409
        body = resp.json()["detail"]
        assert body["code"] == "previous_payment_completed"
        assert "payment_id" not in body
        assert str(prior.id) not in str(body)

    def test_provider_failure_returns_502_and_keeps_holds(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "ep05", commit=True)
        email = _email("ep05")
        coupon = make_coupon(db, popup, current_uses=2)
        prior = _pending(db, tenant_a, popup, coupon=coupon, buyer_email=email)

        with (
            _proof(True),
            patch(
                SIMPLEFI_FACTORY,
                return_value=cancel_client(error=Exception("network error")),
            ),
        ):
            resp = self._post(client, db, popup, email, "valid-sig")

        assert resp.status_code == 502
        assert resp.json()["detail"]["code"] == "payment_cancel_failed"
        assert fresh_payment_status(db, prior.id) == PaymentStatus.PENDING.value
        assert fresh_coupon_uses(db, coupon.id) == 2


# ---------------------------------------------------------------------------
# POST /payments/my/pending/release (authenticated)
# ---------------------------------------------------------------------------


class TestReleasePendingAuthenticatedEndpoint:
    @staticmethod
    def _post(client: TestClient, tenant: Tenants, application_id, human_id=None):
        headers = {"X-Tenant-Id": str(tenant.id)}
        if human_id is not None:
            token = create_access_token(subject=human_id, token_type="human")
            headers["Authorization"] = f"Bearer {token}"
        return client.post(
            "/api/v1/payments/my/pending/release",
            json={"application_id": str(application_id)},
            headers=headers,
        )

    def test_owned_pending_is_cancelled_and_holds_released(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "ap01", commit=True)
        human = make_human(db, tenant_a, commit=True)
        application = make_application(db, tenant_a, popup, human, commit=True)
        coupon = make_coupon(db, popup, current_uses=4)
        prior = _pending(
            db, tenant_a, popup, coupon=coupon, application_id=application.id
        )

        with patch(SIMPLEFI_FACTORY, return_value=cancel_client()):
            resp = self._post(client, tenant_a, application.id, human.id)

        assert resp.status_code == 200
        assert resp.json() == {"released": True}
        assert fresh_payment_status(db, prior.id) == PaymentStatus.CANCELLED.value
        assert fresh_coupon_uses(db, coupon.id) == 3

    def test_missing_token_returns_401(
        self, client: TestClient, tenant_a: Tenants
    ) -> None:
        resp = self._post(client, tenant_a, uuid.uuid4())
        assert resp.status_code == 401

    def test_application_not_owned_returns_404(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "ap03", commit=True)
        owner = make_human(db, tenant_a, commit=True)
        intruder = make_human(db, tenant_a, commit=True)
        application = make_application(db, tenant_a, popup, owner, commit=True)

        resp = self._post(client, tenant_a, application.id, intruder.id)

        assert resp.status_code == 404

    def test_no_pending_returns_released_false_without_provider_call(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "ap04", commit=True)
        human = make_human(db, tenant_a, commit=True)
        application = make_application(db, tenant_a, popup, human, commit=True)

        with patch(SIMPLEFI_FACTORY) as factory:
            resp = self._post(client, tenant_a, application.id, human.id)
            factory.assert_not_called()

        assert resp.status_code == 200
        assert resp.json() == {"released": False}


# ---------------------------------------------------------------------------
# CRUD-level branches the endpoints cannot reach directly
# ---------------------------------------------------------------------------


class TestReleaseGuards:
    def test_open_release_is_noop_when_supersede_disabled(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "rpo07")
        email = _email("flag")
        _pending(db, tenant_a, popup, buyer_email=email)

        with (
            patch.object(app_settings, "SUPERSEDE_PENDING_ENABLED", False),
            patch(SIMPLEFI_FACTORY) as factory,
        ):
            result = payments_crud.release_pending_open(
                db, popup=popup, email=email, cid=uuid.uuid4(), sig="valid-sig"
            )
            factory.assert_not_called()

        assert result.released is False

    def test_authenticated_release_is_noop_when_supersede_disabled(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "rpa04")
        human = make_human(db, tenant_a)
        application = make_application(db, tenant_a, popup, human)
        _pending(db, tenant_a, popup, application_id=application.id)

        with (
            patch.object(app_settings, "SUPERSEDE_PENDING_ENABLED", False),
            patch(SIMPLEFI_FACTORY) as factory,
        ):
            result = payments_crud.release_pending_authenticated(
                db, application_id=application.id, human_id=human.id
            )
            factory.assert_not_called()

        assert result.released is False

    def test_release_after_webhook_cancel_does_not_release_twice(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """The webhook/sweeper cancelled first; the late return-release finds
        no PENDING payment and leaves the coupon alone."""
        popup = _popup(db, tenant_a, "rpo08")
        email = _email("conc")
        coupon = make_coupon(db, popup, current_uses=5)
        prior = _pending(db, tenant_a, popup, coupon=coupon, buyer_email=email)

        payments_crud.update_status(db, prior.id, PaymentStatus.CANCELLED)
        assert fresh_coupon_uses(db, coupon.id) == 4

        with _proof(True), patch(SIMPLEFI_FACTORY) as factory:
            result = payments_crud.release_pending_open(
                db, popup=popup, email=email, cid=uuid.uuid4(), sig="valid-sig"
            )
            factory.assert_not_called()

        assert result.released is False
        assert fresh_coupon_uses(db, coupon.id) == 4
        assert fresh_payment_status(db, prior.id) == PaymentStatus.CANCELLED.value

    def test_lock_not_acquired_returns_false_without_provider_call(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """pg_try_advisory_xact_lock returns False: another return-release owns
        the email, so this caller yields without touching SimpleFI."""
        popup = _popup(db, tenant_a, "lk01")
        email = _email("lock")
        coupon = make_coupon(db, popup, current_uses=3)
        prior = _pending(db, tenant_a, popup, coupon=coupon, buyer_email=email)

        original_exec = db.exec

        def patched_exec(stmt, *args, **kwargs):
            stmt_text = getattr(stmt, "text", None) or str(stmt)
            if "pg_try_advisory_xact_lock" in str(stmt_text):
                result = MagicMock()
                result.scalar.return_value = False
                return result
            return original_exec(stmt, *args, **kwargs)

        with (
            _proof(True),
            patch(SIMPLEFI_FACTORY) as factory,
            patch.object(db, "exec", side_effect=patched_exec),
        ):
            result = payments_crud.release_pending_open(
                db, popup=popup, email=email, cid=uuid.uuid4(), sig="valid-sig"
            )

        assert result.released is False
        factory.assert_not_called()
        assert fresh_payment_status(db, prior.id) == PaymentStatus.PENDING.value
        assert fresh_coupon_uses(db, coupon.id) == 3


# ---------------------------------------------------------------------------
# _supersede_located_pending core
# ---------------------------------------------------------------------------


class TestSupersedeLocatedPendingCore:
    def test_already_cancelled_payment_is_not_released_twice(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """Called with a payment another caller already cancelled: the
        update_status row lock sees the terminal status and skips release."""
        popup = _popup(db, tenant_a, "slp02")
        coupon = make_coupon(db, popup, current_uses=2)
        prior = _pending(db, tenant_a, popup, coupon=coupon)

        payments_crud.update_status(db, prior.id, PaymentStatus.CANCELLED)
        assert fresh_coupon_uses(db, coupon.id) == 1

        db.expire_all()
        stale_prior = db.get(Payments, prior.id)
        assert stale_prior is not None
        with patch(SIMPLEFI_FACTORY, return_value=cancel_client()):
            payments_crud._supersede_located_pending(db, stale_prior, anonymous=True)

        assert fresh_coupon_uses(db, coupon.id) == 1

    def test_core_matches_supersede_wrapper(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """The wrapper and the core called directly leave identical state."""
        popup = _popup(db, tenant_a, "slp05")

        # Exactly ONE pending payment per application: the wrapper locates the
        # prior with an unordered .first(), so a second matching row would make
        # the pick heap-order dependent (flaky under table churn in CI).
        coupon_a = make_coupon(db, popup, current_uses=5)
        application = make_application(db, tenant_a, popup, make_human(db, tenant_a))
        via_wrapper = _pending(
            db, tenant_a, popup, coupon=coupon_a, application_id=application.id
        )
        with patch(SIMPLEFI_FACTORY, return_value=cancel_client()):
            payments_crud.supersede_pending_payments(db, application_id=application.id)

        db.expire_all()
        coupon_c = make_coupon(db, popup, current_uses=5)
        application2 = make_application(db, tenant_a, popup, make_human(db, tenant_a))
        via_core = _pending(
            db, tenant_a, popup, coupon=coupon_c, application_id=application2.id
        )
        with patch(SIMPLEFI_FACTORY, return_value=cancel_client()):
            payments_crud._supersede_located_pending(db, via_core, anonymous=False)

        assert fresh_payment_status(db, via_wrapper.id) == PaymentStatus.CANCELLED.value
        assert fresh_payment_status(db, via_core.id) == PaymentStatus.CANCELLED.value
        assert fresh_coupon_uses(db, coupon_a.id) == 4
        assert fresh_coupon_uses(db, coupon_c.id) == 4

    def test_already_approved_builds_signed_redirect_url(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        """With a success URL and signing secret the 409 carries a signed
        redirect that does not expose the payment id."""
        popup = _popup(db, tenant_a, "slp06")
        set_open_checkout_landing(
            db,
            popup,
            success_url="https://example.com/thank-you",
            signing_secret="test-secret-32-chars-long-xxxxxxxx",
        )
        db.add(popup)
        db.flush()
        prior = _pending(db, tenant_a, popup)

        with (
            patch(
                SIMPLEFI_FACTORY,
                return_value=cancel_client(CancelOutcome.ALREADY_APPROVED),
            ),
            patch.object(payments_crud, "_reconcile_approved"),
            pytest.raises(HTTPException) as exc_info,
        ):
            payments_crud._supersede_located_pending(db, prior, anonymous=True)

        assert exc_info.value.status_code == 409
        detail = exc_info.value.detail
        assert detail["code"] == "previous_payment_completed"
        redirect_url = detail.get("redirect_url")
        assert redirect_url is not None
        assert "example.com/thank-you" in redirect_url
        assert str(prior.id) not in redirect_url

    def test_already_approved_portal_request_gets_safe_internal_redirect(
        self, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _popup(db, tenant_a, "portal-completed")
        prior = _pending(db, tenant_a, popup)

        with (
            patch(
                SIMPLEFI_FACTORY,
                return_value=cancel_client(CancelOutcome.ALREADY_APPROVED),
            ),
            patch.object(payments_crud, "_reconcile_approved"),
            pytest.raises(HTTPException) as exc_info,
        ):
            payments_crud._supersede_located_pending(
                db, prior, anonymous=True, locale="es", return_context="portal"
            )

        detail = exc_info.value.detail
        assert detail["code"] == "previous_payment_completed"
        parsed = urlparse(detail["redirect_url"])
        assert parsed.path.endswith(f"/portal/{popup.slug}/thank-you")
        assert parse_qs(parsed.query) == {"lang": ["es"], "flow": ["checkout"]}
        assert str(prior.id) not in detail["redirect_url"]
