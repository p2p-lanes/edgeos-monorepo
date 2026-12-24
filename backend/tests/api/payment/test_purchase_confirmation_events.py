"""Purchase follows committed confirmation, including checkout return recovery."""

import asyncio
import hmac
import json
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import AsyncMock, MagicMock, Mock
from uuid import UUID, uuid5

import anyio.to_thread
import httpx
import pytest
from fastapi import HTTPException
from sqlmodel import Session, select, text

from app.api.attendee.models import AttendeeProducts
from app.api.outbound_webhook.models import OutboundWebhook
from app.api.payment.crud import payments_crud
from app.api.payment.models import PaymentProducts, Payments
from app.api.payment.schemas import PaymentStatus
from app.core.redis import WebhookClaim
from app.core.security import create_access_token
from app.services import ga4_mp, meta_capi, outbound_webhooks, payment_notifications
from app.services.background_tasks import drain
from app.services.simplefi.client import CancelOutcome
from app.utils.encryption import encrypt
from tests._simplefi import TEST_SIMPLEFI_MERCHANT_ID
from tests.api.payment._pending_hold_helpers import (
    make_human,
    make_pending_payment,
    make_popup,
)
from tests.api.payment.test_payment_idempotency import (
    _make_app_and_attendee,
    _make_free_product,
)


def approved_payment_request(payment_request_id: str) -> dict:
    """SimpleFI's record for an approved one-shot payment request."""
    return {
        "id": payment_request_id,
        "order_id": 1,
        "amount": 100,
        "amount_paid": 100,
        "currency": "ARS",
        "reference": {},
        "status": "approved",
        "status_detail": "approved",
        "transactions": [],
        "card_payment": None,
        "payments": [],
        "installment_plan_id": None,
        "merchant_id": TEST_SIMPLEFI_MERCHANT_ID,
    }


@pytest.fixture
def confirmed_purchase(client, db, test_engine, tenant_a, monkeypatch):
    popup = make_popup(db, tenant_a, slug_prefix="confirmation")
    human = make_human(db, tenant_a)
    application, attendee = _make_app_and_attendee(db, popup, human)
    product = _make_free_product(db, popup)
    product.price = Decimal("100")
    payment = make_pending_payment(
        db, tenant_a, popup, application_id=application.id, with_default_flow=True
    )
    payment.buyer_human_id = human.id
    payment.buyer_snapshot = {
        "name": "Private Buyer",
        "email": "buyer@example.invalid",
        "form_answers": {"private": "Private Answer"},
    }
    payment.ga_client_id = "123.456"
    payment.ga_session_id = "789"
    db.add(payment)
    line = PaymentProducts(
        tenant_id=tenant_a.id,
        payment_id=payment.id,
        product_id=product.id,
        attendee_id=attendee.id,
        quantity=1,
        product_name=product.name,
        product_price=product.price,
        product_category="ticket",
        purchase_metadata={"recipient_key": "Private Recipient Key"},
    )
    db.add(line)
    db.commit()
    payment_id = payment.id
    external_id = payment.external_id
    line_id = line.id
    tenant_id = tenant_a.id
    events = defaultdict(list)

    def capture(provider):
        def send(*, tenant, payment, popup):
            assert tenant.id == tenant_id
            assert payment.id == payment_id
            assert popup.id == payment.popup_id
            assert payment.ga_client_id == "123.456"
            with Session(test_engine) as observer:
                assert observer.get(Payments, payment_id).status == "approved"
                assert (
                    len(
                        observer.exec(
                            select(AttendeeProducts).where(
                                AttendeeProducts.payment_product_id == line_id
                            )
                        ).all()
                    )
                    == 1
                )
            events[provider].append(payment.id)

        return send

    monkeypatch.setattr(meta_capi, "fire_and_forget_purchase_event", capture("meta"))
    monkeypatch.setattr(ga4_mp, "fire_and_forget_purchase_event", capture("ga4"))
    monkeypatch.setattr(
        payment_notifications, "_send_payment_confirmed_email", AsyncMock()
    )
    provider = MagicMock()
    provider.cancel_payment_request.return_value = CancelOutcome.ALREADY_APPROVED
    provider.get_payment_request.side_effect = approved_payment_request
    monkeypatch.setattr(
        "app.services.simplefi.get_simplefi_client", lambda _key: provider
    )
    # Replays must reach the handlers: the database is the idempotency guard.
    monkeypatch.setattr(
        "app.core.redis.webhook_cache.claim",
        lambda _fingerprint: (WebhookClaim.ACQUIRED, "token"),
    )
    headers = {
        "Authorization": f"Bearer {create_access_token(subject=human.id, token_type='human')}",
        "X-Tenant-Id": str(tenant_a.id),
    }

    def release():
        return client.post(
            "/api/v1/payments/my/pending/release",
            json={"application_id": str(application.id)},
            headers=headers,
        )

    def webhook(event_type="new_card_payment"):
        return client.post(
            "/api/v1/payments/webhook/simplefi",
            json={
                "id": f"evt-{external_id}",
                "event_type": event_type,
                "entity_type": "payment_request",
                "entity_id": external_id,
                "data": {
                    "payment_request": {
                        "id": external_id,
                        "order_id": 1,
                        "amount": 100,
                        "amount_paid": 100,
                        "currency": "ARS",
                        "reference": {},
                        "status": "approved",
                        "status_detail": "approved",
                        "transactions": [],
                        "card_payment": None,
                        "payments": [],
                        "installment_plan_id": None,
                    },
                    "new_payment": None,
                },
            },
        )

    return payment_id, line_id, events, release, webhook


@pytest.mark.parametrize("first", ["return", "webhook"])
def test_confirmation_and_replays_dispatch_once(
    confirmed_purchase, db, test_engine, first
):
    payment_id, line_id, events, release, webhook = confirmed_purchase
    with Session(test_engine) as stale_session:
        stale_payment = stale_session.get(Payments, payment_id)
        assert stale_payment.status == "pending"
        if first == "return":
            response = release()
            assert response.status_code == 409
            detail = response.json()["detail"]
            assert set(detail) == {"code", "message", "redirect_url"}
            assert detail["code"] == "previous_payment_completed"
            assert detail["message"] == "Your previous payment was completed."
            assert detail["redirect_url"].endswith("/passes")
        else:
            assert webhook().status_code == 200
        assert dict(events) == {"meta": [payment_id], "ga4": [payment_id]}
        assert release().json() == {"released": False}
        assert webhook().status_code == 200
        assert webhook().status_code == 200
        # Approval must refresh preloaded PENDING state under its existing lock.
        assert (
            payments_crud.approve_payment(stale_session, payment_id).status
            == "approved"
        )

    db.expire_all()
    assert db.get(Payments, payment_id).status == PaymentStatus.APPROVED.value
    assert (
        len(
            db.exec(
                select(AttendeeProducts).where(
                    AttendeeProducts.payment_product_id == line_id
                )
            ).all()
        )
        == 1
    )
    assert dict(events) == {"meta": [payment_id], "ga4": [payment_id]}


def test_concurrent_approvals_dispatch_once(confirmed_purchase, test_engine):
    payment_id, _, events, _, _ = confirmed_purchase
    ready = Barrier(2)

    def approve():
        with Session(test_engine) as session:
            assert session.get(Payments, payment_id).status == "pending"
            ready.wait(timeout=10)
            return payments_crud.approve_payment(session, payment_id).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(approve) for _ in range(2)]
        assert [future.result(timeout=30) for future in futures] == [
            "approved",
            "approved",
        ]
    assert dict(events) == {"meta": [payment_id], "ga4": [payment_id]}


@pytest.mark.parametrize("failed_provider", ["meta", "ga4"])
def test_notification_failure_does_not_undo_return_confirmation(
    confirmed_purchase, db, monkeypatch, failed_provider
):
    payment_id, _, events, release, _ = confirmed_purchase

    def fail(**_kwargs):
        raise RuntimeError("Notification unavailable")

    monkeypatch.setattr(
        meta_capi if failed_provider == "meta" else ga4_mp,
        "fire_and_forget_purchase_event",
        fail,
    )
    response = release()
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "previous_payment_completed"
    db.expire_all()
    assert db.get(Payments, payment_id).status == "approved"
    other_provider = "ga4" if failed_provider == "meta" else "meta"
    assert dict(events) == {other_provider: [payment_id]}


def test_failed_fulfillment_does_not_dispatch_purchase(
    confirmed_purchase, db, monkeypatch
):
    payment_id, _, events, release, _ = confirmed_purchase

    def reject(*_args, **_kwargs):
        raise HTTPException(status_code=422, detail="Recipient could not be fulfilled")

    monkeypatch.setattr(payments_crud, "_reconcile_payment_fulfillment", reject)
    assert release().status_code == 422
    db.expire_all()
    assert db.get(Payments, payment_id).status == "pending"
    assert dict(events) == {}


def test_webhook_lookup_failure_does_not_undo_confirmation(
    confirmed_purchase, monkeypatch
):
    payment_id, _, events, _, webhook = confirmed_purchase

    def fail(session, _payment, _sale_time):
        session.exec(text("SELECT 1 / 0"))

    monkeypatch.setattr(outbound_webhooks, "schedule_payment_approved", fail)
    assert webhook("new_payment").json() == {
        "message": "Payment status updated successfully"
    }
    assert dict(events) == {"meta": [payment_id], "ga4": [payment_id]}


@pytest.fixture
def outbound_posts(confirmed_purchase, db, test_engine, tenant_b, monkeypatch):
    payment_id, *_ = confirmed_purchase
    payment = db.get(Payments, payment_id)
    popup_elsewhere = make_popup(db, payment.tenant, slug_prefix="unrelated")
    targets = [
        (payment.tenant_id, payment.popup_id, True, "popup"),
        (payment.tenant_id, None, True, "tenant"),
        (payment.tenant_id, popup_elsewhere.id, True, "other-popup"),
        (payment.tenant_id, payment.popup_id, False, "disabled"),
        (tenant_b.id, None, True, "foreign-tenant"),
    ]
    hooks = {}
    for tenant_id, popup_id, enabled, name in targets:
        hook = OutboundWebhook(
            tenant_id=tenant_id,
            popup_id=popup_id,
            enabled=enabled,
            name=name,
            url_encrypted=encrypt(f"http://127.0.0.1:8080/{name}"),
            signing_secret_encrypted=encrypt(f"signing-{name}"),
            event_types=["payment.approved"],
        )
        hooks[f"/{name}"] = hook.id
        db.add(hook)
    db.commit()
    monkeypatch.setattr(
        "app.core.config.settings.OUTBOUND_WEBHOOKS_ALLOW_PRIVATE", True
    )
    monkeypatch.setattr(outbound_webhooks, "engine", test_engine)
    # Run without Redis: the DB approval transition is the only duplicate guard.
    monkeypatch.setattr("app.core.redis.get_redis", Mock(return_value=None))
    post = Mock(return_value=httpx.Response(204))
    monkeypatch.setattr(
        outbound_webhooks.httpx,
        "AsyncHTTPTransport",
        lambda **_: httpx.MockTransport(post),
    )
    yield post, hooks
    with Session(test_engine) as session:
        for hook_id in hooks.values():
            session.delete(session.get(OutboundWebhook, hook_id))
        session.commit()


@pytest.mark.parametrize("manual", [False, True])
def test_outbound_webhooks_send_once_when_approval_repeats(
    confirmed_purchase, test_engine, outbound_posts, manual
):
    payment_id, *_ = confirmed_purchase

    async def approve_twice():
        with Session(test_engine) as session:
            for _ in range(2):
                payment = (
                    payments_crud.update_status(
                        session, payment_id, PaymentStatus.APPROVED
                    )
                    if manual
                    else payments_crud.approve_payment(session, payment_id)
                )
                assert payment.status == PaymentStatus.APPROVED.value
        await drain(2.0)

    asyncio.run(approve_twice())
    post, _ = outbound_posts
    assert sorted(call.args[0].url.path for call in post.call_args_list) == [
        "/popup",
        "/tenant",
    ]


@pytest.mark.parametrize(
    "paths", [("approve", "approve"), ("approve", "manual"), ("manual", "manual")]
)
def test_outbound_webhooks_send_once_when_approvals_race(
    confirmed_purchase, test_engine, outbound_posts, paths
):
    payment_id, *_ = confirmed_purchase
    ready = Barrier(len(paths))

    def approve(path: str) -> str:
        with Session(test_engine) as session:
            assert session.get(Payments, payment_id).status == "pending"
            ready.wait(timeout=10)
            if path == "manual":
                payment = payments_crud.update_status(
                    session, payment_id, PaymentStatus.APPROVED
                )
            else:
                payment = payments_crud.approve_payment(session, payment_id)
            return payment.status

    async def race() -> list[str]:
        # Worker threads of the running loop, like sync route handlers, so the
        # winner's spawn() reaches this loop and drain() can await the POSTs.
        statuses = await asyncio.gather(
            *(anyio.to_thread.run_sync(approve, path) for path in paths)
        )
        await drain(2.0)
        return statuses

    assert asyncio.run(race()) == ["approved"] * len(paths)
    post, _ = outbound_posts
    assert sorted(call.args[0].url.path for call in post.call_args_list) == [
        "/popup",
        "/tenant",
    ]


def test_simplefi_webhook_replay_delivers_one_event_per_match(
    confirmed_purchase, client, test_engine, outbound_posts
):
    payment_id, _, _, _, webhook = confirmed_purchase
    assert webhook("new_payment").json() == {
        "message": "Payment status updated successfully"
    }
    assert webhook("new_payment").json() == {"message": "Payment status unchanged"}
    client.portal.call(drain, 2.0)

    post, hooks = outbound_posts
    requests = {call.args[0].url.path: call.args[0] for call in post.call_args_list}
    assert post.call_count == 2
    assert requests.keys() == {"/popup", "/tenant"}
    payload = json.loads(requests["/popup"].content)
    assert payload["type"] == "payment.approved"
    assert payload["test"] is False
    for path, request in requests.items():
        timestamp, signature = request.headers["x-edgeos-signature"].split(",")
        assert (
            signature
            == "v1="
            + hmac.digest(
                f"signing-{path[1:]}".encode(),
                timestamp.removeprefix("t=").encode() + b"." + request.content,
                "sha256",
            ).hex()
        )
        assert UUID(request.headers["x-edgeos-delivery"]) == uuid5(
            hooks[path], str(payment_id)
        )
        assert request.headers["x-edgeos-event"] == "payment.approved"
        assert request.headers["Content-Type"] == "application/json"
        for private in (
            b"Private Buyer",
            b"buyer@example.invalid",
            b"Private Answer",
            b"Private Recipient Key",
        ):
            assert private not in request.content
    with Session(test_engine) as session:
        payment = session.get(Payments, payment_id)
        assert payment.status == PaymentStatus.APPROVED.value
        assert payload["text"].splitlines()[:3] == [
            f"*{payment.popup.name}* — 100.00 ARS",
            f"1 × {payment.products_snapshot[0].product_name}",
            "Tickets: 1",
        ]
        for path, hook_id in hooks.items():
            row = session.get(OutboundWebhook, hook_id)
            assert row.last_delivery_status == ("204" if path in requests else None)
        assert payload["data"] == {
            "payment_id": str(payment.id),
            "popup": {
                "id": str(payment.popup_id),
                "name": payment.popup.name,
                "slug": payment.popup.slug,
            },
            "amount": "100.00",
            "currency": "ARS",
            "items": [
                {
                    "product_id": str(payment.products_snapshot[0].product_id),
                    "name": payment.products_snapshot[0].product_name,
                    "category": "ticket",
                    "quantity": 1,
                }
            ],
            "ticket_count": 1,
            "sale_time": payload["created_at"],
            "time_zone": "UTC",
            "coupon_code": None,
            "discount_value": None,
            "group": None,
            "attribution": None,
        }
        assert payment.external_id.encode() not in requests["/popup"].content
    assert payload["text"].endswith(" UTC")
