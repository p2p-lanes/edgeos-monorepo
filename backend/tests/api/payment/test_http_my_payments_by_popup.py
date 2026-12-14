"""HTTP integration tests for GET /payments/my/popup/{popup_id} — CAP-D.

Phase 4: route-level tests covering the full HTTP stack.

Spec scenarios:
1. 401 — no OTP session
2. Empty result when human has no payments for popup → 200, empty list
3. Application-linked payments appear in results
4. Direct-sale payments appear via attendee.human_id ownership
5. Both legs combined, no duplicates
6. limit=100 (max) → 200
7. limit=101 (exceeds max) → 422
8. Other popups, other humans and other tenants are excluded
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.application.models import Applications
from app.api.application.schemas import ApplicationStatus
from app.api.attendee.models import AttendeeProducts, Attendees
from app.api.check_in.models import CheckIn
from app.api.human.models import Humans
from app.api.payment.models import PaymentProducts, Payments
from app.api.payment.schemas import PaymentStatus
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants
from app.core.security import create_access_token
from tests._flow_helpers import application_flow_id

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _human_token(human: Humans) -> str:
    return create_access_token(subject=human.id, token_type="human")


def _auth(human: Humans) -> dict[str, str]:
    return {"Authorization": f"Bearer {_human_token(human)}"}


def _make_human(db: Session, tenant: Tenants, *, suffix: str) -> Humans:
    human = Humans(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"http-capd-{suffix}-{uuid.uuid4().hex[:8]}@test.com",
    )
    db.add(human)
    db.commit()
    db.refresh(human)
    return human


def _make_popup(db: Session, tenant: Tenants, *, suffix: str) -> Popups:
    popup = Popups(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name=f"HTTP-CAPD Popup {suffix}",
        slug=f"http-capd-{suffix}-{uuid.uuid4().hex[:6]}",
    )
    db.add(popup)
    db.commit()
    db.refresh(popup)
    return popup


def _make_app_payment(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    human: Humans,
) -> Payments:
    """Create an application-linked payment owned by human."""
    application = Applications(
        sales_flow_id=application_flow_id(db, popup.id),
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        popup_id=popup.id,
        human_id=human.id,
        status=ApplicationStatus.ACCEPTED.value,
    )
    db.add(application)
    db.flush()

    payment = Payments(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        application_id=application.id,
        popup_id=popup.id,
        status=PaymentStatus.APPROVED.value,
        amount=Decimal("100"),
        currency="USD",
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)
    return payment


def _make_product(db: Session, tenant: Tenants, popup: Popups, *, suffix: str):
    from app.api.product.models import Products

    product = Products(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        popup_id=popup.id,
        name=f"Test Product CAPD {suffix}",
        slug=f"test-prod-capd-{suffix}-{uuid.uuid4().hex[:6]}",
        price=Decimal("50"),
        category="standard",
    )
    db.add(product)
    db.flush()
    return product


def _make_direct_payment(
    db: Session,
    tenant: Tenants,
    popup: Popups,
    human: Humans,
) -> Payments:
    """Create a direct-sale payment owned via attendee.human_id == human.id."""
    attendee = Attendees(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        application_id=None,
        popup_id=popup.id,
        human_id=human.id,
        name="Direct Buyer",
        category="main",
    )
    db.add(attendee)
    db.flush()

    payment = Payments(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        application_id=None,
        popup_id=popup.id,
        status=PaymentStatus.APPROVED.value,
        amount=Decimal("50"),
        currency="USD",
    )
    db.add(payment)
    db.flush()

    product = _make_product(db, tenant, popup, suffix="direct-httpd")
    pp = PaymentProducts(
        tenant_id=tenant.id,
        payment_id=payment.id,
        product_id=product.id,
        attendee_id=attendee.id,
        quantity=1,
        product_name="Direct Product",
        product_price=Decimal("50"),
        product_category="standard",
        product_currency="USD",
    )
    db.add(pp)
    db.commit()
    db.refresh(payment)
    return payment


def _payments_url(popup_id: uuid.UUID) -> str:
    return f"/api/v1/payments/my/popup/{popup_id}"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestListMyPaymentsByPopupHttp:
    """HTTP integration tests for GET /payments/my/popup/{popup_id} (CAP-D)."""

    def test_no_auth_returns_401(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """Unauthenticated request returns 401."""
        popup = _make_popup(db, tenant_a, suffix="d-noauth")
        response = client.get(_payments_url(popup.id))
        assert response.status_code == 401

    def test_empty_result_when_no_payments(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """Human with no payments for popup → 200, empty list, total=0."""
        popup = _make_popup(db, tenant_a, suffix="d-empty")
        human = _make_human(db, tenant_a, suffix="d-empty")

        response = client.get(_payments_url(popup.id), headers=_auth(human))

        assert response.status_code == 200
        body = response.json()
        assert body["results"] == []
        assert body["paging"]["total"] == 0
        assert body["paging"]["limit"] == 50

    def test_application_linked_payments_returned(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """Application-linked payments appear in results."""
        popup = _make_popup(db, tenant_a, suffix="d-apppay")
        human = _make_human(db, tenant_a, suffix="d-apppay")
        payment = _make_app_payment(db, tenant_a, popup, human)

        response = client.get(_payments_url(popup.id), headers=_auth(human))

        assert response.status_code == 200
        body = response.json()
        assert body["paging"]["total"] == 1
        assert len(body["results"]) == 1
        assert body["results"][0]["id"] == str(payment.id)

    def test_direct_sale_payments_returned(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """Direct-sale payments appear via attendee.human_id ownership."""
        popup = _make_popup(db, tenant_a, suffix="d-dirpay")
        human = _make_human(db, tenant_a, suffix="d-dirpay")
        payment = _make_direct_payment(db, tenant_a, popup, human)

        response = client.get(_payments_url(popup.id), headers=_auth(human))

        assert response.status_code == 200
        body = response.json()
        assert body["paging"]["total"] == 1
        assert body["results"][0]["id"] == str(payment.id)

    def test_compatibility_owner_cannot_see_buyer_unit_details(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _make_popup(db, tenant_a, suffix="compatibility-unit-authority")
        compatibility_owner = _make_human(db, tenant_a, suffix="compatibility-owner")
        buyer = _make_human(db, tenant_a, suffix="buyer")
        payment = _make_direct_payment(db, tenant_a, popup, compatibility_owner)
        payment.buyer_human_id = buyer.id
        line = payment.products_snapshot[0]
        unit = AttendeeProducts(
            tenant_id=tenant_a.id,
            attendee_id=None,
            product_id=line.product_id,
            payment_id=payment.id,
            payment_product_id=line.id,
            unit_index=0,
            check_in_code="BUYERONLY",
            product_category_snapshot="parking",
            requires_check_in_snapshot=True,
        )
        db.add_all([payment, unit])
        db.commit()

        response = client.get(
            _payments_url(popup.id), headers=_auth(compatibility_owner)
        )

        assert response.status_code == 200, response.text
        result = response.json()["results"][0]
        assert result["id"] == str(payment.id)
        assert result["products_snapshot"][0]["units"] == []

    def test_buyer_units_report_their_last_scan(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _make_popup(db, tenant_a, suffix="unit-last-scan")
        buyer = _make_human(db, tenant_a, suffix="scan-buyer")
        payment = _make_direct_payment(db, tenant_a, popup, buyer)
        payment.buyer_human_id = buyer.id
        line = payment.products_snapshot[0]
        scanned, unused = (
            AttendeeProducts(
                tenant_id=tenant_a.id,
                attendee_id=None,
                product_id=line.product_id,
                payment_id=payment.id,
                payment_product_id=line.id,
                unit_index=index,
                check_in_code=f"SCAN{index}{uuid.uuid4().hex[:4].upper()}",
                product_category_snapshot="merch",
                requires_check_in_snapshot=True,
            )
            for index in range(2)
        )
        db.add_all([payment, scanned, unused])
        db.commit()
        first = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)
        for occurred_at in (first, first + timedelta(hours=1)):
            db.add(
                CheckIn(
                    tenant_id=tenant_a.id,
                    attendee_product_id=scanned.id,
                    popup_id=popup.id,
                    occurred_at=occurred_at,
                    payload={"source": "qr"},
                )
            )
        db.commit()

        response = client.get(_payments_url(popup.id), headers=_auth(buyer))

        assert response.status_code == 200, response.text
        units = {
            unit["id"]: unit
            for unit in response.json()["results"][0]["products_snapshot"][0]["units"]
        }
        assert datetime.fromisoformat(units[str(scanned.id)]["last_scan_at"]) == (
            first + timedelta(hours=1)
        )
        assert units[str(unused.id)]["last_scan_at"] is None

    def test_legacy_status_and_non_ticket_snapshot_remain_visible(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """The portal projection receives legacy provenance and raw payment status."""
        popup = _make_popup(db, tenant_a, suffix="d-legacy-projection")
        human = _make_human(db, tenant_a, suffix="d-legacy-projection")
        payment = _make_direct_payment(db, tenant_a, popup, human)
        payment.status = "provider_delayed"
        payment.sales_flow_id = None
        db.add(payment)
        db.commit()

        response = client.get(_payments_url(popup.id), headers=_auth(human))

        assert response.status_code == 200
        result = response.json()["results"][0]
        assert result["status"] == "provider_delayed"
        assert result["sales_flow_id"] is None
        assert result["products_snapshot"] == [
            {
                "product_name": "Direct Product",
                "product_category": "standard",
                "requires_check_in_snapshot": None,
                "quantity": 1,
                "product_price": "50.00",
                "product_currency": "USD",
                "attendee_name": "Direct Buyer",
                "product_description": None,
                "effective_unit_price": None,
                "product_id": result["products_snapshot"][0]["product_id"],
                "attendee_id": result["products_snapshot"][0]["attendee_id"],
                "payment_recipient_id": None,
                "recipient_key": None,
                "created_at": result["products_snapshot"][0]["created_at"],
                "units": [],
            }
        ]

    def test_direct_payment_reusing_application_attendee_remains_buyer_owned(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """Direct payment history follows the buyer's real attendee identity."""
        popup = _make_popup(db, tenant_a, suffix="d-reused-attendee")
        human = _make_human(db, tenant_a, suffix="d-reused-attendee")
        application = Applications(
            sales_flow_id=application_flow_id(db, popup.id),
            tenant_id=tenant_a.id,
            popup_id=popup.id,
            human_id=human.id,
            status=ApplicationStatus.ACCEPTED.value,
        )
        db.add(application)
        db.flush()
        attendee = Attendees(
            tenant_id=tenant_a.id,
            application_id=application.id,
            popup_id=popup.id,
            human_id=human.id,
            name="Application Buyer",
            category="main",
        )
        payment = Payments(
            tenant_id=tenant_a.id,
            application_id=None,
            popup_id=popup.id,
            status=PaymentStatus.APPROVED.value,
            amount=Decimal("50"),
            currency="USD",
        )
        product = _make_product(db, tenant_a, popup, suffix="reused-attendee")
        db.add_all([attendee, payment])
        db.flush()
        db.add(
            PaymentProducts(
                tenant_id=tenant_a.id,
                payment_id=payment.id,
                product_id=product.id,
                attendee_id=attendee.id,
                quantity=1,
                product_name="Direct Product",
                product_price=Decimal("50"),
                product_category="standard",
                product_currency="USD",
            )
        )
        db.commit()

        response = client.get(_payments_url(popup.id), headers=_auth(human))

        assert response.status_code == 200, response.text
        assert response.json()["paging"]["total"] == 1
        assert response.json()["results"][0]["id"] == str(payment.id)

    def test_both_legs_no_duplicates(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """Both application and direct-sale payments appear, no duplicates."""
        popup = _make_popup(db, tenant_a, suffix="d-bothpay")
        human = _make_human(db, tenant_a, suffix="d-bothpay")
        app_pay = _make_app_payment(db, tenant_a, popup, human)
        dir_pay = _make_direct_payment(db, tenant_a, popup, human)

        response = client.get(_payments_url(popup.id), headers=_auth(human))

        assert response.status_code == 200
        body = response.json()
        assert body["paging"]["total"] == 2
        ids = {r["id"] for r in body["results"]}
        assert str(app_pay.id) in ids
        assert str(dir_pay.id) in ids

    def test_limit_100_is_accepted(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """limit=100 (the maximum) → 200."""
        popup = _make_popup(db, tenant_a, suffix="d-maxlim")
        human = _make_human(db, tenant_a, suffix="d-maxlim")

        response = client.get(
            f"{_payments_url(popup.id)}?limit=100",
            headers=_auth(human),
        )

        assert response.status_code == 200

    def test_limit_over_100_returns_422(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """limit=101 (exceeds max) → 422 validation error."""
        popup = _make_popup(db, tenant_a, suffix="d-overlim")
        human = _make_human(db, tenant_a, suffix="d-overlim")

        response = client.get(
            f"{_payments_url(popup.id)}?limit=101",
            headers=_auth(human),
        )

        assert response.status_code == 422

    def test_other_popup_payments_are_excluded(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup_a = _make_popup(db, tenant_a, suffix="d-iso-pa")
        popup_b = _make_popup(db, tenant_a, suffix="d-iso-pb")
        human = _make_human(db, tenant_a, suffix="d-iso-popup")
        payment_a = _make_app_payment(db, tenant_a, popup_a, human)
        _make_app_payment(db, tenant_a, popup_b, human)

        response = client.get(_payments_url(popup_a.id), headers=_auth(human))

        assert response.status_code == 200
        body = response.json()
        assert body["paging"]["total"] == 1
        assert [r["id"] for r in body["results"]] == [str(payment_a.id)]

    def test_other_human_payments_are_excluded(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        popup = _make_popup(db, tenant_a, suffix="d-iso-human")
        human_a = _make_human(db, tenant_a, suffix="d-iso-ha")
        human_b = _make_human(db, tenant_a, suffix="d-iso-hb")
        payment_a = _make_app_payment(db, tenant_a, popup, human_a)
        _make_app_payment(db, tenant_a, popup, human_b)
        _make_direct_payment(db, tenant_a, popup, human_b)

        response = client.get(_payments_url(popup.id), headers=_auth(human_a))

        assert response.status_code == 200
        body = response.json()
        assert body["paging"]["total"] == 1
        assert [r["id"] for r in body["results"]] == [str(payment_a.id)]

    def test_cross_tenant_popup_returns_empty(
        self, client: TestClient, db: Session, tenant_a: Tenants, tenant_b: Tenants
    ) -> None:
        """Popup from tenant_b viewed by tenant_a human → RLS isolates → empty results."""
        popup_b = _make_popup(db, tenant_b, suffix="d-xtenant")
        human_a = _make_human(db, tenant_a, suffix="d-xtenant")

        response = client.get(_payments_url(popup_b.id), headers=_auth(human_a))

        assert response.status_code == 200
        body = response.json()
        assert body["results"] == []
        assert body["paging"]["total"] == 0

    def test_pagination_skip_and_limit(
        self, client: TestClient, db: Session, tenant_a: Tenants
    ) -> None:
        """skip=1, limit=1 with 2 payments → 1 result, total=2."""
        popup = _make_popup(db, tenant_a, suffix="d-paged")
        human = _make_human(db, tenant_a, suffix="d-paged")
        _make_app_payment(db, tenant_a, popup, human)
        _make_direct_payment(db, tenant_a, popup, human)

        response = client.get(
            f"{_payments_url(popup.id)}?skip=1&limit=1",
            headers=_auth(human),
        )

        assert response.status_code == 200
        body = response.json()
        assert body["paging"]["total"] == 2
        assert len(body["results"]) == 1
        assert body["paging"]["offset"] == 1
        assert body["paging"]["limit"] == 1
