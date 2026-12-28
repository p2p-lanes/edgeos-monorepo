import asyncio
import json
import socket
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4, uuid5

import httpx
import pytest
from loguru import logger

from app.api.payment.schemas import PaymentType
from app.core.config import Environment, settings
from app.services import outbound_webhooks as webhooks
from app.services.webhook_destinations import (
    InvalidWebhookDestination,
    resolve_destination,
)
from app.utils.encryption import encrypt

SALE_TIME = datetime(2027, 10, 1, 21, 15, tzinfo=UTC)
URL = "https://receiver.example/secret-path?token=synthetic-token"


@pytest.fixture
def target():
    return webhooks.WebhookTarget(
        uuid4(), uuid4(), encrypt(URL), encrypt("signing-key")
    )


@pytest.fixture
def public_endpoint(monkeypatch):
    answers = [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("8.8.8.8", 443))
    ]
    resolve = AsyncMock(return_value=answers)
    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", resolve)
    return resolve


@pytest.fixture
def payment():
    popup_id = uuid4()
    line = SimpleNamespace(
        product_id=uuid4(),
        product_name="Weekend <pass>",
        product_category="ticket",
        quantity=1,
        attendee=SimpleNamespace(name="Private Attendee"),
        purchase_metadata={"note": "Private Answer"},
    )
    return SimpleNamespace(
        id=uuid4(),
        tenant_id=uuid4(),
        popup_id=popup_id,
        popup=SimpleNamespace(id=popup_id, slug="ny-2027", name="Edge City NY 2027"),
        amount=Decimal("1500.00"),
        currency="USD",
        payment_type=PaymentType.PASS_PURCHASE.value,
        granted_by_user_id=None,
        buyer_snapshot={"name": "Private Buyer", "email": "buyer@example.invalid"},
        coupon_code=None,
        discount_value=None,
        group=None,
        external_id="private-external-id",
        products_snapshot=[
            line,
            line,
            SimpleNamespace(
                product_id=uuid4(),
                product_name="Pin & sticker",
                product_category="merch",
                quantity=1,
            ),
        ],
    )


def _schedule(payment, target, monkeypatch):
    session = Mock()
    session.exec.return_value.all.return_value = [
        (target.id, target.url_encrypted, target.signing_secret_encrypted)
    ]
    monkeypatch.setattr(
        webhooks.event_settings_crud,
        "get_popup_timezone",
        lambda *_: "America/New_York",
    )
    spawn = Mock()
    monkeypatch.setattr(webhooks, "spawn", spawn)
    webhooks.schedule_payment_approved(session, payment, SALE_TIME)
    spawn.assert_called_once()
    sender, destination, text, data = spawn.call_args.args
    assert sender is webhooks.deliver
    assert destination.id == target.id
    assert destination.tenant_id == payment.tenant_id
    return text, data


def test_schedule_snapshots_public_order_info(payment, target, monkeypatch):
    text, data = _schedule(payment, target, monkeypatch)
    assert text == (
        "*Edge City NY 2027* — $1,500.00 USD\n"
        "1 × Pin &amp; sticker\n2 × Weekend &lt;pass&gt;\n"
        "Tickets: 2\nSale time: 2027-10-01 17:15:00 EDT"
    )
    assert data == {
        "payment_id": str(payment.id),
        "popup": {
            "id": str(payment.popup_id),
            "slug": "ny-2027",
            "name": "Edge City NY 2027",
        },
        "amount": "1500.00",
        "currency": "USD",
        "ticket_count": 2,
        "time_zone": "America/New_York",
        "sale_time": SALE_TIME.isoformat(),
        "coupon_code": None,
        "discount_value": None,
        "group": None,
        "attribution": None,
        "items": [
            {
                "product_id": str(payment.products_snapshot[2].product_id),
                "name": "Pin & sticker",
                "category": "merch",
                "quantity": 1,
            },
            {
                "product_id": str(payment.products_snapshot[0].product_id),
                "name": "Weekend <pass>",
                "category": "ticket",
                "quantity": 2,
            },
        ],
    }
    for private in (
        "Private Buyer",
        "buyer@example.invalid",
        "Private Attendee",
        "Private Answer",
        "private-external-id",
    ):
        assert private not in text + json.dumps(data)


@pytest.mark.parametrize(
    ("coupon", "group", "discount", "lines"),
    [
        ("SAVE10", False, "10.00", ["Code: SAVE10 (10% off)"]),
        (None, True, "20", ["Group: Alumni &amp; Friends"]),
        (
            "SAVE10",
            True,
            "10",
            ["Code: SAVE10 (10% off)", "Group: Alumni &amp; Friends"],
        ),
        (None, False, "30", []),
    ],
)
def test_sale_discounts(payment, target, monkeypatch, coupon, group, discount, lines):
    payment.coupon_code = coupon
    payment.discount_value = Decimal(discount)
    if group:
        payment.group = SimpleNamespace(
            id=uuid4(), name="Alumni & Friends", slug="alumni"
        )
    text, data = _schedule(payment, target, monkeypatch)
    assert text.splitlines()[5:] == lines
    assert data["coupon_code"] == coupon
    assert data["discount_value"] == str(int(Decimal(discount)))
    if group:
        assert data["group"] == {
            "id": str(payment.group.id),
            "name": "Alumni & Friends",
            "slug": "alumni",
        }
    else:
        assert data["group"] is None


def test_sale_source(payment, target, monkeypatch):
    utm = {
        "utm_campaign": "spring-launch",
        "utm_medium": "email",
        "utm_source": "newsletter",
        "utm_content": "footer",
    }
    payment.buyer_snapshot["attribution"] = {
        **utm,
        "fbclid": "private",
        "anonymous_id": "private",
        "landing_segment": "private",
        "buyer_email": "private",
        "name": "private",
    }
    text, data = _schedule(payment, target, monkeypatch)
    assert data["attribution"] == utm
    assert text.splitlines()[5:] == [
        "Source: newsletter / email / spring-launch / footer"
    ]


def test_hostile_sale_source(payment, target, monkeypatch):
    payment.buyer_snapshot["attribution"] = {
        "utm_source": "<!channel>\n<@U1> @here <https://evil.com|click> & www.evil.com",
        "utm_campaign": "x" * 500,
        "utm_content": "buyer@example.invalid",
        "utm_medium": ["not text"],
    }
    text, data = _schedule(payment, target, monkeypatch)
    assert text.splitlines()[5:] == [
        "Source: &lt;!channel&gt; &lt;＠U1&gt; ＠here &lt;https：//evil．com|click&gt; &amp; www．evil．com / "
        + "x" * 80
    ]
    assert data["attribution"]["utm_campaign"] == "x" * 256
    assert "buyer@example.invalid" not in json.dumps(data)


@pytest.mark.parametrize("reason", ["free", "fee", "grant", "no_match"])
def test_exclusions_return_before_loading_order(payment, monkeypatch, reason):
    session = Mock()
    session.exec.return_value.all.return_value = []
    if reason == "free":
        payment.amount = Decimal("0")
    elif reason == "fee":
        payment.payment_type = PaymentType.APPLICATION_FEE.value
    elif reason == "grant":
        payment.granted_by_user_id = uuid4()
    del payment.products_snapshot
    spawn = Mock()
    monkeypatch.setattr(webhooks, "spawn", spawn)
    webhooks.schedule_payment_approved(session, payment, SALE_TIME)
    assert session.exec.call_count == (1 if reason == "no_match" else 0)
    spawn.assert_not_called()


def test_live_delivery_does_not_need_redis(target, public_endpoint, monkeypatch):
    # Duplicate protection comes from the single approval transition in the
    # database, so live sends must not depend on Redis being configured.
    monkeypatch.setattr("app.core.redis.get_redis", Mock(return_value=None))
    post = Mock(return_value=httpx.Response(204))
    monkeypatch.setattr(
        httpx, "AsyncHTTPTransport", lambda **_: httpx.MockTransport(post)
    )
    record = Mock()
    monkeypatch.setattr(webhooks, "_record_delivery", record)
    text, data = webhooks.test_order_details(None, "UTC")
    result = asyncio.run(webhooks.deliver(target, text, data))
    assert result.ok
    assert result.status_code == 204
    post.assert_called_once()
    request = post.call_args.args[0]
    delivery_id = str(uuid5(target.id, data["payment_id"]))
    assert request.headers["x-edgeos-delivery"] == delivery_id
    assert json.loads(request.content)["id"] == delivery_id
    assert json.loads(request.content)["test"] is False
    record.assert_called_once()
    assert record.call_args.args[0] == target
    assert record.call_args.args[2] == "204"
    public_endpoint.assert_awaited_once()


@pytest.mark.parametrize(
    ("results", "delays", "status", "error"),
    [
        (
            [httpx.Response(429, headers={"Retry-After": "4"}), httpx.Response(200)],
            [4],
            200,
            None,
        ),
        (
            [httpx.Response(429, headers={"Retry-After": "120"}), httpx.Response(200)],
            [10],
            200,
            None,
        ),
        (
            [httpx.ConnectError, httpx.Response(503), httpx.Response(200)],
            [1, 2],
            200,
            None,
        ),
        ([httpx.Response(503)] * 3, [1, 2], 503, None),
        ([httpx.ReadTimeout], [], None, "timeout"),
        ([httpx.WriteError], [], None, "error"),
        ([httpx.Response(403)], [], 403, None),
        (
            [httpx.Response(302, headers={"Location": "https://127.0.0.1"})],
            [],
            302,
            None,
        ),
    ],
)
def test_retry_policy_pins_host_and_never_logs_secrets(
    target, public_endpoint, results, delays, status, error, monkeypatch
):
    attempts = []

    def post(request):
        result = results[len(attempts)]
        attempts.append(request)
        assert request.method == "POST"
        assert str(request.url) == URL.replace("receiver.example", "8.8.8.8")
        assert request.headers["host"] == "receiver.example"
        assert request.extensions["sni_hostname"] == "receiver.example"
        if isinstance(result, type):
            raise result(f"request to {request.url} failed", request=request)
        return result

    monkeypatch.setattr(
        httpx, "AsyncHTTPTransport", lambda **_: httpx.MockTransport(post)
    )
    monkeypatch.setattr(webhooks, "_record_delivery", Mock())
    sleep = AsyncMock()
    monkeypatch.setattr(webhooks.asyncio, "sleep", sleep)
    logs = []
    sink = logger.add(lambda message: logs.append(str(message)))
    try:
        text, data = webhooks.test_order_details(None, "UTC")
        result = asyncio.run(webhooks.deliver(target, text, data, test=True))
    finally:
        logger.remove(sink)
    assert result.status_code == status
    assert result.error == error
    assert result.ok is (status == 200)
    assert len(attempts) == len(results)
    assert [call.args[0] for call in sleep.await_args_list] == delays
    assert len({request.headers["x-edgeos-delivery"] for request in attempts}) == 1
    assert len({request.content for request in attempts}) == 1
    assert all("secret-path" not in log and "signing-key" not in log for log in logs)
    public_endpoint.assert_awaited_once()


@pytest.mark.parametrize(
    "url",
    [
        "http://8.8.8.8/",
        "file:///var/run/example",
        "https://user:pw@8.8.8.8/",
        "https://127.0.0.1/",
        "https://10.1.2.3/",
        "https://224.0.0.1/",
        "https://0.0.0.0/",
        "https://240.0.0.1/",
        "https://169.254.1.1/",
        "https://100.64.0.1/",
        "https://[::1]/",
        "https://[::]/",
        "https://[::ffff:10.1.2.3]/",
        "https://[fe80::1]/",
        "https://[ff02::1]/",
        "https://[fc00::1]/",
        "https://[64:ff9b::]/",
    ],
)
def test_disallowed_destinations(url, monkeypatch):
    monkeypatch.setattr(settings, "OUTBOUND_WEBHOOKS_ALLOW_PRIVATE", False)
    with pytest.raises(InvalidWebhookDestination):
        asyncio.run(resolve_destination(url))


def test_private_opt_in_only_applies_to_dev(monkeypatch):
    monkeypatch.setattr(settings, "OUTBOUND_WEBHOOKS_ALLOW_PRIVATE", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.DEV)
    assert asyncio.run(resolve_destination("http://127.0.0.1:8080"))[1] == "127.0.0.1"
    monkeypatch.setattr(settings, "ENVIRONMENT", Environment.PRODUCTION)
    with pytest.raises(InvalidWebhookDestination):
        asyncio.run(resolve_destination("https://127.0.0.1:8080"))


def test_dns_is_checked_again_before_delivery(target, public_endpoint, monkeypatch):
    monkeypatch.setattr(settings, "OUTBOUND_WEBHOOKS_ALLOW_PRIVATE", False)
    asyncio.run(resolve_destination(URL))
    public_endpoint.return_value.append(
        (
            socket.AF_INET6,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            "",
            ("::ffff:127.0.0.1", 443, 0, 0),
        )
    )
    monkeypatch.setattr(webhooks, "_record_delivery", Mock())
    transport = Mock()
    monkeypatch.setattr(httpx, "AsyncHTTPTransport", transport)
    text, data = webhooks.test_order_details(None, "UTC")
    result = asyncio.run(webhooks.deliver(target, text, data, test=True))
    assert not result.ok
    assert result.status_code is None
    assert "public addresses" in result.error
    assert public_endpoint.await_count == 2
    transport.assert_not_called()
