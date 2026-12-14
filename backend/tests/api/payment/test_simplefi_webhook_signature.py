"""SimpleFI notifications carry an Ed25519 signature per merchant account.

SimpleFI signs with the merchant's private key; the webhook checks ``v2`` with
the public key stored next to the API key that created the payment. "log" only
reports the result; "enforce" rejects anything that is not validly signed,
before the provider is even asked about the payment.
"""

import json
import time
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.payment.models import Payments
from app.api.payment.schemas import PaymentStatus
from app.api.payment.simplefi_verification import resolve_simplefi_credentials
from app.api.sales_flow.models import SalesFlows
from app.core.config import settings
from app.services.simplefi.signature import (
    SignatureCheck,
    SignatureVerification,
    b64url_encode,
    check_signature,
    normalize_public_key,
    verify_signature,
)
from tests._flow_helpers import application_flow_id
from tests._simplefi import TEST_SIMPLEFI_API_KEY
from tests.api.payment.test_simplefi_webhook_verification import (  # noqa: F401
    FakeProvider,
    _payment_event,
    _payment_request,
    pending_payment,
    provider,
)

BODY = b'{"event_type":"new_payment"}'
NOW = 1_800_000_000


def _public_key(private: Ed25519PrivateKey) -> str:
    raw = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return "sfwhpk_" + b64url_encode(raw)


def _sign(private: Ed25519PrivateKey, timestamp: int, body: bytes) -> str:
    return b64url_encode(private.sign(f"{timestamp}.".encode() + body))


# Fixed seeds: Ed25519 is deterministic, so test ids stay stable across
# pytest-xdist workers.
PRIVATE = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
PUBLIC = _public_key(PRIVATE)
OTHER = Ed25519PrivateKey.from_private_bytes(bytes(range(32, 64)))


def _header(
    private: Ed25519PrivateKey = PRIVATE, body: bytes = BODY, timestamp: int = NOW
) -> str:
    return f"t={timestamp},v2={_sign(private, timestamp, body)}"


def _check(header: str | None, *, key: str | None = PUBLIC, now: int = NOW):
    return check_signature(body=BODY, header=header, public_key=key, now=now)


# ---------------------------------------------------------------------------
# check_signature
# ---------------------------------------------------------------------------


def test_signature_produced_like_simplefi_is_valid() -> None:
    assert _check(_header()) == SignatureCheck.VALID


def test_padded_signature_is_also_accepted() -> None:
    signature = _sign(PRIVATE, NOW, BODY)
    padded = signature + "=" * (-len(signature) % 4)

    assert _check(f"t={NOW},v2={padded}") == SignatureCheck.VALID


def test_any_valid_v2_is_accepted_during_a_key_rotation() -> None:
    # After a rotation SimpleFI signs with both keys for a while.
    header = f"t={NOW},v2={_sign(OTHER, NOW, BODY)},v2={_sign(PRIVATE, NOW, BODY)}"

    assert _check(header) == SignatureCheck.VALID
    assert verify_signature(
        body=BODY, header=header, public_key=PUBLIC, now=NOW
    ) == SignatureVerification(SignatureCheck.VALID, v2_index=1)


def test_a_legacy_v1_alongside_v2_is_ignored() -> None:
    header = f"t={NOW},v1=deadbeef,v2={_sign(PRIVATE, NOW, BODY)}"

    assert verify_signature(
        body=BODY, header=header, public_key=PUBLIC, now=NOW
    ) == SignatureVerification(SignatureCheck.VALID, v2_index=0)


def test_only_v2_counts_not_v1() -> None:
    assert _check(f"t={NOW},v1={_sign(PRIVATE, NOW, BODY)}") == (
        SignatureCheck.MALFORMED
    )


def _tampered_signature() -> str:
    signature = bytearray(PRIVATE.sign(f"{NOW}.".encode() + BODY))
    signature[0] ^= 0x01
    return f"t={NOW},v2={b64url_encode(bytes(signature))}"


@pytest.mark.parametrize(
    ("header", "key", "now", "expected"),
    [
        (_header(), None, NOW, SignatureCheck.NO_PUBLIC_KEY),
        (_header(), "", NOW, SignatureCheck.NO_PUBLIC_KEY),
        (_header(), "sfwhpk_tooshort", NOW, SignatureCheck.NO_PUBLIC_KEY),
        (None, PUBLIC, NOW, SignatureCheck.MISSING),
        ("", PUBLIC, NOW, SignatureCheck.MISSING),
        ("garbage", PUBLIC, NOW, SignatureCheck.MALFORMED),
        (f"t={NOW}", PUBLIC, NOW, SignatureCheck.MALFORMED),
        ("t=abc,v2=00", PUBLIC, NOW, SignatureCheck.MALFORMED),
        (_header(), PUBLIC, NOW + 301, SignatureCheck.STALE),
        (_header(), PUBLIC, NOW - 301, SignatureCheck.STALE),
        (_header(private=OTHER), PUBLIC, NOW, SignatureCheck.MISMATCH),
        (_header(body=b"{}"), PUBLIC, NOW, SignatureCheck.MISMATCH),
        (_tampered_signature(), PUBLIC, NOW, SignatureCheck.MISMATCH),
        (f"t={NOW},v2=not*base64!", PUBLIC, NOW, SignatureCheck.MISMATCH),
        (f"t={NOW},v2=AAAA", PUBLIC, NOW, SignatureCheck.MISMATCH),
    ],
    ids=[
        "no_key",
        "empty_key",
        "malformed_key",
        "no_header",
        "empty_header",
        "garbage",
        "no_v2",
        "bad_t",
        "future_t",
        "past_t",
        "other_key",
        "other_body",
        "tampered_signature",
        "not_base64",
        "short_signature",
    ],
)
def test_invalid_signatures(
    header: str | None, key: str | None, now: int, expected: SignatureCheck
) -> None:
    assert _check(header, key=key, now=now) == expected


def test_within_tolerance_is_valid() -> None:
    assert _check(_header(), now=NOW + 300) == SignatureCheck.VALID
    assert _check(_header(), now=NOW - 300) == SignatureCheck.VALID


def test_timestamp_is_part_of_the_signed_payload() -> None:
    signature = _sign(PRIVATE, NOW, BODY)

    assert _check(f"t={NOW + 1},v2={signature}") == SignatureCheck.MISMATCH


# ---------------------------------------------------------------------------
# Public key format, checked when it is saved
# ---------------------------------------------------------------------------


def test_public_key_is_normalized() -> None:
    assert normalize_public_key(f"  {PUBLIC}\n") == PUBLIC
    assert normalize_public_key("   ") is None
    assert normalize_public_key(None) is None


@pytest.mark.parametrize(
    "value",
    [
        "sfwhsec_" + b64url_encode(b"\x00" * 32),  # a secret, not a public key
        b64url_encode(b"\x00" * 32),  # no prefix
        "sfwhpk_" + b64url_encode(b"\x00" * 31),
        "sfwhpk_" + b64url_encode(b"\x00" * 33),
        "sfwhpk_" + "*" * 43,
    ],
)
def test_malformed_public_key_is_rejected(value: str) -> None:
    with pytest.raises(ValueError, match="SimpleFi webhook public key"):
        normalize_public_key(value)


def _admin_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_popup_rejects_a_malformed_public_key_with_422(
    client: TestClient, admin_token_tenant_a: str
) -> None:
    created = client.post(
        "/api/v1/popups",
        headers=_admin_headers(admin_token_tenant_a),
        json={"name": f"Signature popup {uuid.uuid4().hex[:8]}"},
    )
    assert created.status_code == 201, created.text
    url = f"/api/v1/popups/{created.json()['id']}"

    bad = client.patch(
        url,
        headers=_admin_headers(admin_token_tenant_a),
        json={"simplefi_webhook_public_key": "sfwhpk_abc"},
    )
    assert bad.status_code == 422, bad.text
    assert "SimpleFi webhook public key" in bad.text

    good = client.patch(
        url,
        headers=_admin_headers(admin_token_tenant_a),
        json={"simplefi_webhook_public_key": f" {PUBLIC} "},
    )
    assert good.status_code == 200, good.text
    assert good.json()["simplefi_webhook_public_key"] == PUBLIC

    cleared = client.patch(
        url,
        headers=_admin_headers(admin_token_tenant_a),
        json={"simplefi_webhook_public_key": ""},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["simplefi_webhook_public_key"] is None


def _attach_flow(db: Session, payment: Payments) -> SalesFlows:
    """Put ``payment`` on its popup's default flow, as checkout does."""
    flow = db.get(SalesFlows, application_flow_id(db, payment.popup_id))
    assert flow is not None
    payment.sales_flow_id = flow.id
    db.add(payment)
    db.commit()
    return flow


def test_sales_flow_rejects_a_malformed_public_key_with_422(
    client: TestClient,
    db: Session,
    admin_token_tenant_a: str,
    pending_payment: Payments,  # noqa: F811
) -> None:
    flow_id = _attach_flow(db, pending_payment).id
    url = f"/api/v1/sales-flows/{flow_id}"

    bad = client.patch(
        url,
        headers=_admin_headers(admin_token_tenant_a),
        json={"simplefi_webhook_public_key": "sfwhpk_" + "A" * 10},
    )
    assert bad.status_code == 422, bad.text

    good = client.patch(
        url,
        headers=_admin_headers(admin_token_tenant_a),
        json={"simplefi_webhook_public_key": PUBLIC},
    )
    assert good.status_code == 200, good.text
    db.expire_all()
    assert db.get(SalesFlows, flow_id).simplefi_webhook_public_key == PUBLIC


# ---------------------------------------------------------------------------
# Which key: the one stored with the API key that created the payment
# ---------------------------------------------------------------------------


class _FakeDb:
    def __init__(self, flow: Any) -> None:
        self.flow = flow

    def get(self, _model: Any, _id: Any) -> Any:
        return self.flow


_POPUP = SimpleNamespace(simplefi_api_key="popup-key", simplefi_webhook_public_key="p")


@pytest.mark.parametrize(
    ("flow", "expected"),
    [
        (None, ("popup-key", "p")),
        (
            SimpleNamespace(
                simplefi_api_key="flow-key", simplefi_webhook_public_key="f"
            ),
            ("flow-key", "f"),
        ),
        (
            SimpleNamespace(
                simplefi_api_key="flow-key", simplefi_webhook_public_key=None
            ),
            ("flow-key", None),
        ),
        # A public key without its own API key cannot verify the popup's account.
        (
            SimpleNamespace(simplefi_api_key=None, simplefi_webhook_public_key="f"),
            ("popup-key", "p"),
        ),
    ],
)
def test_key_comes_from_the_account_that_created_the_payment(
    flow: Any, expected: tuple[str | None, str | None]
) -> None:
    payment = SimpleNamespace(sales_flow_id=uuid.uuid4(), popup=_POPUP)

    assert resolve_simplefi_credentials(_FakeDb(flow), payment) == expected  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------


@pytest.fixture
def signed_payment(db: Session, pending_payment: Payments) -> Payments:  # noqa: F811
    popup = pending_payment.popup
    popup.simplefi_webhook_public_key = PUBLIC
    db.add(popup)
    db.commit()
    return pending_payment


def _mode(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setattr(settings, "SIMPLEFI_WEBHOOK_SIGNATURE", mode)


def _post(
    client: TestClient,
    body: dict[str, Any],
    *,
    signer: Ed25519PrivateKey | None = PRIVATE,
    rotated_from: Ed25519PrivateKey | None = None,
    tamper_body: bool = False,
    timestamp: int | None = None,
):
    raw = json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if signer is not None:
        ts = int(time.time()) if timestamp is None else timestamp
        # During a rotation SimpleFI also signs with the previous key, first.
        signatures = [
            _sign(key, ts, raw) for key in (rotated_from, signer) if key is not None
        ]
        headers["X-SimpleFi-Signature"] = f"t={ts}," + ",".join(
            f"v2={signature}" for signature in signatures
        )
    if tamper_body:
        raw = json.dumps({**body, "id": "evt-tampered"}).encode()
    return client.post(
        "/api/v1/payments/webhook/simplefi", content=raw, headers=headers
    )


def _approval(payment: Payments, provider: FakeProvider) -> dict[str, Any]:  # noqa: F811
    external_id = payment.external_id
    assert external_id is not None
    provider.payment_requests[external_id] = _payment_request(external_id)
    return _payment_event("new_card_payment", external_id)


def _status(db: Session, payment: Payments) -> str:
    db.expire_all()
    return db.get(Payments, payment.id).status


def test_enforce_accepts_a_validly_signed_notification(
    client: TestClient,
    db: Session,
    signed_payment: Payments,
    provider: FakeProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mode(monkeypatch, "enforce")

    response = _post(client, _approval(signed_payment, provider))

    assert response.status_code == 200, response.text
    assert _status(db, signed_payment) == PaymentStatus.APPROVED.value


@pytest.mark.parametrize(
    "variant",
    ["unsigned", "other_key", "tampered_body", "stale"],
)
def test_enforce_rejects_without_touching_anything(
    client: TestClient,
    db: Session,
    signed_payment: Payments,
    provider: FakeProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    variant: str,
) -> None:
    _mode(monkeypatch, "enforce")
    kwargs: dict[str, Any] = {
        "unsigned": {"signer": None},
        "other_key": {"signer": OTHER},
        "tampered_body": {"tamper_body": True},
        "stale": {"timestamp": int(time.time()) - 301},
    }[variant]

    response = _post(client, _approval(signed_payment, provider), **kwargs)

    assert response.status_code == 401, response.text
    assert provider.calls == []
    assert _status(db, signed_payment) == PaymentStatus.PENDING.value


def test_enforce_rejects_when_the_account_has_no_public_key(
    client: TestClient,
    db: Session,
    pending_payment: Payments,  # noqa: F811
    provider: FakeProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mode(monkeypatch, "enforce")

    response = _post(client, _approval(pending_payment, provider))

    assert response.status_code == 401, response.text
    assert provider.calls == []
    assert _status(db, pending_payment) == PaymentStatus.PENDING.value


def test_enforce_uses_the_flow_key_when_the_flow_has_its_own_account(
    client: TestClient,
    db: Session,
    signed_payment: Payments,
    provider: FakeProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _mode(monkeypatch, "enforce")
    flow_private = Ed25519PrivateKey.generate()
    flow = _attach_flow(db, signed_payment)
    flow.simplefi_api_key = TEST_SIMPLEFI_API_KEY
    flow.simplefi_webhook_public_key = _public_key(flow_private)
    db.add(flow)
    db.commit()

    # Signed by the popup's account: not the account that created the payment.
    rejected = _post(client, _approval(signed_payment, provider), signer=PRIVATE)
    assert rejected.status_code == 401, rejected.text
    assert _status(db, signed_payment) == PaymentStatus.PENDING.value

    accepted = _post(client, _approval(signed_payment, provider), signer=flow_private)
    assert accepted.status_code == 200, accepted.text
    assert _status(db, signed_payment) == PaymentStatus.APPROVED.value


@pytest.mark.parametrize("mode", ["log", "off"])
@pytest.mark.parametrize("signer", [None, OTHER], ids=["unsigned", "other_key"])
def test_log_and_off_still_process_unsigned_or_invalid_notifications(
    client: TestClient,
    db: Session,
    signed_payment: Payments,
    provider: FakeProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    signer: Ed25519PrivateKey | None,
) -> None:
    # Provider confirmation still guards state; the signature only adds to it.
    _mode(monkeypatch, mode)

    response = _post(client, _approval(signed_payment, provider), signer=signer)

    assert response.status_code == 200, response.text
    assert _status(db, signed_payment) == PaymentStatus.APPROVED.value


def test_log_mode_logs_the_result(
    client: TestClient,
    signed_payment: Payments,
    provider: FakeProvider,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from loguru import logger

    _mode(monkeypatch, "log")
    messages: list[str] = []
    sink = logger.add(lambda m: messages.append(str(m)), level="INFO")
    try:
        _post(client, _approval(signed_payment, provider), signer=OTHER)
        # Mid-rotation: the stored key matches SimpleFI's second signature.
        _post(
            client,
            _approval(signed_payment, provider),
            rotated_from=OTHER,
        )
    finally:
        logger.remove(sink)

    assert any("SimpleFI webhook signature mismatch" in m for m in messages)
    assert any("mode=log" in m for m in messages)
    assert any(
        "SimpleFI webhook signature valid" in m and "v2_index=1" in m for m in messages
    )
