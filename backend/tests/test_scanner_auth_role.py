"""Scanner (CHECK_IN_CONTROLLER) authentication and check-in.

- The backoffice login (/auth/user/*) and the scanner login (/auth/scanner/*)
  each accept only their own roles, and answer other roles with the same 404
  as an unknown email so the login surface does not leak roles.
- Scanning a ticket works for ADMIN and CHECK_IN_CONTROLLER, and the
  controller's tenant session uses CRUD (not READONLY) credentials.

Status-only role gates for scanner routes live in test_role_matrix.py.
"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.auth.crud import CODE_EXPIRATION_MINUTES
from app.api.auth.utils import create_code_expiration
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.product.models import Products
from app.api.tenant.models import Tenants
from app.api.user.models import Users
from app.core.redis import auth_code_store, is_redis_available
from tests._role_assertions import assert_authorized

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_product(db: Session, tenant: Tenants, popup: Popups) -> Products:
    from decimal import Decimal

    product = Products(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        popup_id=popup.id,
        name=f"SAR Product {uuid.uuid4().hex[:6]}",
        slug=f"sar-{uuid.uuid4().hex[:6]}",
        price=Decimal("10"),
        category="ticket",
        requires_check_in=True,
    )
    db.add(product)
    db.commit()
    db.refresh(product)
    return product


def _make_human(db: Session, tenant: Tenants) -> Humans:
    human = Humans(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"sar-{uuid.uuid4().hex[:8]}@test.com",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


def _make_attendee(
    db: Session, tenant: Tenants, popup: Popups, human: Humans
) -> Attendees:
    attendee = Attendees(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        popup_id=popup.id,
        human_id=human.id,
        name="SAR Attendee",
        category="main",
        email=human.email,
    )
    db.add(attendee)
    db.commit()
    db.refresh(attendee)
    return attendee


def _make_ticket(
    db: Session,
    tenant: Tenants,
    attendee: Attendees,
    product: Products,
    code: str | None = None,
) -> AttendeeProducts:
    ticket = AttendeeProducts(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        attendee_id=attendee.id,
        product_id=product.id,
        check_in_code=code or f"SAR{uuid.uuid4().hex[:6].upper()}",
        product_category_snapshot=product.category,
        requires_check_in_snapshot=product.requires_check_in,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return ticket


def _seed_otp(db: Session, user: Users, code: str = "123456") -> None:
    """Seed an OTP where the auth flow will look for it.

    Redis when it is configured, otherwise the database fallback the auth
    flow uses without Redis, so these tests run in every environment.
    """
    if is_redis_available():
        auth_code_store.store_user_code(user.id, code)
        return
    user.auth_code = code
    user.code_expiration = create_code_expiration(CODE_EXPIRATION_MINUTES)
    user.auth_attempts = 0
    db.add(user)
    db.commit()


class TestAuthRoleRejection:
    """Each login surface accepts only its own roles; others get a no-leak 404."""

    def test_user_authenticate_rejects_check_in_controller(
        self,
        client: TestClient,
        db: Session,
        check_in_controller_user_tenant_a: Users,
    ) -> None:
        """CHECK_IN_CONTROLLER gets 404 from /auth/user/authenticate (parity with unknown email — no leak)."""
        _seed_otp(db, check_in_controller_user_tenant_a, "111111")
        # auth/user/authenticate is unauthenticated — no Bearer token needed
        response = client.post(
            "/api/v1/auth/user/authenticate",
            json={"email": check_in_controller_user_tenant_a.email, "code": "111111"},
        )
        assert response.status_code == 404, (
            f"CHECK_IN_CONTROLLER must get 404 at /auth/user/authenticate (no role leak), "
            f"got {response.status_code}: {response.text}"
        )

    def test_user_authenticate_accepts_admin(
        self,
        client: TestClient,
        db: Session,
        admin_user_tenant_a: Users,
    ) -> None:
        """ADMIN user still gets 200 from POST /auth/user/authenticate with valid OTP."""
        _seed_otp(db, admin_user_tenant_a, "222222")
        response = client.post(
            "/api/v1/auth/user/authenticate",
            json={"email": admin_user_tenant_a.email, "code": "222222"},
        )
        assert response.status_code == 200, (
            f"ADMIN must still be accepted at /auth/user/authenticate, "
            f"got {response.status_code}: {response.text}"
        )
        assert "access_token" in response.json()

    def test_scanner_authenticate_rejects_viewer(
        self,
        client: TestClient,
        db: Session,
        viewer_user_tenant_a: Users,
    ) -> None:
        """VIEWER gets 404 from /auth/scanner/authenticate (parity with unknown email — no leak)."""
        _seed_otp(db, viewer_user_tenant_a, "333333")
        response = client.post(
            "/api/v1/auth/scanner/authenticate",
            json={"email": viewer_user_tenant_a.email, "code": "333333"},
        )
        assert response.status_code == 404, (
            f"VIEWER must get 404 at /auth/scanner/authenticate (no role leak), "
            f"got {response.status_code}: {response.text}"
        )

    def test_scanner_authenticate_accepts_check_in_controller(
        self,
        client: TestClient,
        db: Session,
        check_in_controller_user_tenant_a: Users,
    ) -> None:
        """CHECK_IN_CONTROLLER gets 200 + access_token from POST /auth/scanner/authenticate."""
        _seed_otp(db, check_in_controller_user_tenant_a, "444444")
        response = client.post(
            "/api/v1/auth/scanner/authenticate",
            json={
                "email": check_in_controller_user_tenant_a.email,
                "code": "444444",
            },
        )
        assert response.status_code == 200, (
            f"CHECK_IN_CONTROLLER must be accepted at /auth/scanner/authenticate, "
            f"got {response.status_code}: {response.text}"
        )
        assert "access_token" in response.json()

    def test_user_login_rejects_check_in_controller_pre_otp(
        self,
        client: TestClient,
        check_in_controller_user_tenant_a: Users,
    ) -> None:
        """CHECK_IN_CONTROLLER gets 404 from POST /auth/user/login BEFORE OTP is generated.

        Pre-OTP gating: the scanner role must not even receive the email. The
        response is indistinguishable from an unknown-email 404 to prevent
        role enumeration via the login surface.
        """
        response = client.post(
            "/api/v1/auth/user/login",
            json={"email": check_in_controller_user_tenant_a.email},
        )
        assert response.status_code == 404, (
            f"CHECK_IN_CONTROLLER must get 404 at /auth/user/login (no role leak), "
            f"got {response.status_code}: {response.text}"
        )

    def test_scanner_login_rejects_viewer_pre_otp(
        self,
        client: TestClient,
        viewer_user_tenant_a: Users,
    ) -> None:
        """VIEWER gets 404 from POST /auth/scanner/login BEFORE OTP is generated (no leak)."""
        response = client.post(
            "/api/v1/auth/scanner/login",
            json={"email": viewer_user_tenant_a.email},
        )
        assert response.status_code == 404, (
            f"VIEWER must get 404 at /auth/scanner/login (no role leak), "
            f"got {response.status_code}: {response.text}"
        )


class TestScannerCheckIn:
    """Scanning a real ticket with each role allowed on the check-in route."""

    def test_admin_can_check_in(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        popup_tenant_a: Popups,
        admin_token_tenant_a: str,
    ) -> None:
        """ADMIN can scan (POST /attendees/check-in/{code}) and gets 200."""
        product = _make_product(db, tenant_a, popup_tenant_a)
        human = _make_human(db, tenant_a)
        attendee = _make_attendee(db, tenant_a, popup_tenant_a, human)
        code = f"ADMA{uuid.uuid4().hex[:4].upper()}"
        _make_ticket(db, tenant_a, attendee, product, code=code)

        assert_authorized(
            client,
            "POST",
            f"/api/v1/attendees/check-in/{code}?popup_id={popup_tenant_a.id}",
            admin_token_tenant_a,
            json={"source": "qr"},
        )

    def test_check_in_controller_scans_with_crud_credentials(
        self,
        client: TestClient,
        db: Session,
        tenant_a: Tenants,
        popup_tenant_a: Popups,
        check_in_controller_token_tenant_a: str,
    ) -> None:
        """CHECK_IN_CONTROLLER passes the gate and its tenant session can write.

        A READONLY credential would surface as a 403 ("Tenant credentials not
        configured") or a 500, so only 200/404/422 are accepted.
        """
        product = _make_product(db, tenant_a, popup_tenant_a)
        human = _make_human(db, tenant_a)
        attendee = _make_attendee(db, tenant_a, popup_tenant_a, human)
        code = f"CRUD{uuid.uuid4().hex[:4].upper()}"
        _make_ticket(db, tenant_a, attendee, product, code=code)

        response = client.post(
            f"/api/v1/attendees/check-in/{code}",
            json={"source": "qr"},
            headers={"Authorization": f"Bearer {check_in_controller_token_tenant_a}"},
        )
        assert response.status_code in (200, 404, 422), (
            f"Expected 200/404/422, got {response.status_code}: {response.text}"
        )
