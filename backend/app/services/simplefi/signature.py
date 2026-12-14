"""Check the Ed25519 signature SimpleFI puts on every notification.

SimpleFI sends ``X-SimpleFi-Signature: t=<unix seconds>,v2=<sig>``. ``v2`` is
an Ed25519 signature of ``f"{t}."`` followed by the raw request body, made
with the merchant's private key and encoded as unpadded base64url. EdgeOS only
checks ``v2`` against the merchant's public key; any other field in the header
(such as a legacy ``v1`` HMAC) is ignored, whether it is there or not.

There can be more than one ``v2`` (for a while after the merchant rotates its
key): the notification is valid if any of them verifies, and the position of
the one that did is reported so a rotation can be followed in the logs. The timestamp changes
on every delivery attempt, retries included, so a stale timestamp means a
replay.

The public key is ``sfwhpk_`` followed by the unpadded base64url of the 32 raw
bytes of the Ed25519 key. It is not a secret.
"""

from __future__ import annotations

import base64
import binascii
import time
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import AfterValidator

SIGNATURE_HEADER = "X-SimpleFi-Signature"
SIGNATURE_VERSION = "v2"
PUBLIC_KEY_PREFIX = "sfwhpk_"
PUBLIC_KEY_BYTES = 32
TIMESTAMP_TOLERANCE_SECONDS = 300


class SignatureCheck(StrEnum):
    VALID = "valid"
    NO_PUBLIC_KEY = "no_public_key"
    MISSING = "missing"
    MALFORMED = "malformed"
    STALE = "stale"
    MISMATCH = "mismatch"


def _b64url_decode(value: str) -> bytes:
    """Unpadded (or padded) base64url, strictly: no foreign characters."""
    stripped = value.rstrip("=")
    return base64.b64decode(
        stripped + "=" * (-len(stripped) % 4), altchars=b"-_", validate=True
    )


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def parse_public_key(value: str) -> Ed25519PublicKey:
    """The key behind ``sfwhpk_…``; ``ValueError`` if it is not one."""
    if not value.startswith(PUBLIC_KEY_PREFIX):
        raise ValueError(f"must start with {PUBLIC_KEY_PREFIX}")
    try:
        raw = _b64url_decode(value[len(PUBLIC_KEY_PREFIX) :])
    except (binascii.Error, ValueError):
        raise ValueError("is not valid base64url") from None
    if len(raw) != PUBLIC_KEY_BYTES:
        raise ValueError(f"must encode {PUBLIC_KEY_BYTES} bytes, got {len(raw)}")
    return Ed25519PublicKey.from_public_bytes(raw)


def normalize_public_key(value: str | None) -> str | None:
    """Validator for the stored column: blank clears it, anything else must parse."""
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    try:
        parse_public_key(value)
    except ValueError as exc:
        raise ValueError(
            f"SimpleFi webhook public key {exc}. Copy it from My account → API "
            "in the SimpleFi backoffice."
        ) from None
    return value


# Input type for the stored key on create and update schemas: a malformed key
# is a 422 on save instead of a notification that can never be checked.
SimpleFiWebhookPublicKey = Annotated[str | None, AfterValidator(normalize_public_key)]


def signed_payload(timestamp: int, body: bytes) -> bytes:
    return f"{timestamp}.".encode() + body


def _parse(header: str) -> tuple[int, list[str]] | None:
    timestamp: int | None = None
    signatures: list[str] = []
    for part in header.split(","):
        key, sep, value = part.strip().partition("=")
        if not sep or not value:
            continue
        if key == "t":
            try:
                timestamp = int(value)
            except ValueError:
                return None
        elif key == SIGNATURE_VERSION:
            signatures.append(value)
    if timestamp is None or not signatures:
        return None
    return timestamp, signatures


def _verifies(key: Ed25519PublicKey, signature: str, payload: bytes) -> bool:
    try:
        key.verify(_b64url_decode(signature), payload)
    except (InvalidSignature, binascii.Error, ValueError):
        return False
    return True


@dataclass(frozen=True)
class SignatureVerification:
    result: SignatureCheck
    # Position, among the header's ``v2`` values, of the one that verified.
    v2_index: int | None = None


def verify_signature(
    *,
    body: bytes,
    header: str | None,
    public_key: str | None,
    now: float | None = None,
    tolerance_seconds: int = TIMESTAMP_TOLERANCE_SECONDS,
) -> SignatureVerification:
    """Check ``header`` for a valid SimpleFI ``v2`` signature of ``body``."""
    if not public_key:
        return SignatureVerification(SignatureCheck.NO_PUBLIC_KEY)
    try:
        key = parse_public_key(public_key)
    except ValueError:
        # Stored values are validated on save; treat a bad one as absent.
        return SignatureVerification(SignatureCheck.NO_PUBLIC_KEY)
    if not header:
        return SignatureVerification(SignatureCheck.MISSING)
    parsed = _parse(header)
    if parsed is None:
        return SignatureVerification(SignatureCheck.MALFORMED)
    timestamp, signatures = parsed
    current = time.time() if now is None else now
    if abs(current - timestamp) > tolerance_seconds:
        return SignatureVerification(SignatureCheck.STALE)
    payload = signed_payload(timestamp, body)
    for index, candidate in enumerate(signatures):
        if _verifies(key, candidate, payload):
            return SignatureVerification(SignatureCheck.VALID, index)
    return SignatureVerification(SignatureCheck.MISMATCH)


def check_signature(
    *,
    body: bytes,
    header: str | None,
    public_key: str | None,
    now: float | None = None,
    tolerance_seconds: int = TIMESTAMP_TOLERANCE_SECONDS,
) -> SignatureCheck:
    """Just the outcome of ``verify_signature``."""
    return verify_signature(
        body=body,
        header=header,
        public_key=public_key,
        now=now,
        tolerance_seconds=tolerance_seconds,
    ).result
