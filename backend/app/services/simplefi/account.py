"""Who a SimpleFI API key belongs to, as SimpleFI itself answers it.

When an organiser saves an API key on a popup or a sales flow, EdgeOS asks
SimpleFI which merchant the key belongs to and which public key that
merchant signs its notifications with, and stores both next to the key. The
organiser sees the merchant's name instead of an opaque token, and the
public key no longer has to be copied by hand from SimpleFI's backoffice.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx
from loguru import logger
from starlette.concurrency import run_in_threadpool

from app.services.simplefi.client import get_simplefi_client
from app.services.simplefi.signature import normalize_public_key


@dataclass(frozen=True)
class SimpleFIAccount:
    merchant_id: str
    merchant_name: str
    webhook_public_key: str


class SimpleFIAccountError(Exception):
    """The key could not be resolved to an account.

    ``rejected`` means SimpleFI refused the key itself (401/403); anything else
    is SimpleFI being unreachable or answering something unexpected, which a
    retry may fix.
    """

    def __init__(self, *, rejected: bool) -> None:
        super().__init__("api_key_rejected" if rejected else "provider_unavailable")
        self.rejected = rejected


class SimpleFIAccountTarget(Protocol):
    """A row that stores a SimpleFI account: a popup or a sales flow."""

    simplefi_api_key: str | None
    simplefi_merchant_id: str | None
    simplefi_merchant_name: str | None
    simplefi_webhook_public_key: str | None


def _required_str(record: dict[str, Any], field: str) -> str:
    value = record.get(field)
    if isinstance(value, int):
        value = str(value)
    if not isinstance(value, str) or not value.strip():
        raise SimpleFIAccountError(rejected=False)
    return value.strip()


def lookup_simplefi_account(api_key: str) -> SimpleFIAccount:
    """Resolve ``api_key`` to its merchant and webhook public key.

    Raises ``SimpleFIAccountError``. Nothing about the key, the provider
    response or the exception is logged: they can carry the credential.
    """
    client = get_simplefi_client(api_key)
    try:
        merchant = client.get_my_merchant()
        public_key_record = client.get_my_webhook_public_key()
    except httpx.HTTPStatusError as exc:
        rejected = exc.response.status_code in (401, 403)
        logger.warning("SimpleFI account lookup returned {}", exc.response.status_code)
        raise SimpleFIAccountError(rejected=rejected) from None
    except Exception:
        logger.warning("SimpleFI account lookup failed")
        raise SimpleFIAccountError(rejected=False) from None

    merchant_id = _required_str(merchant, "id")
    merchant_name = _required_str(merchant, "name")
    try:
        public_key = normalize_public_key(
            _required_str(public_key_record, "public_key")
        )
    except ValueError:
        logger.warning("SimpleFI account lookup: unusable webhook public key")
        raise SimpleFIAccountError(rejected=False) from None
    if public_key is None:
        raise SimpleFIAccountError(rejected=False)

    # Both answers must describe the same merchant.
    key_merchant = public_key_record.get("merchant_id")
    if key_merchant is not None and str(key_merchant) != merchant_id:
        logger.warning("SimpleFI account lookup: public key of another merchant")
        raise SimpleFIAccountError(rejected=False)

    return SimpleFIAccount(
        merchant_id=merchant_id,
        merchant_name=merchant_name,
        webhook_public_key=public_key,
    )


def apply_simplefi_account(
    target: SimpleFIAccountTarget, account: SimpleFIAccount | None
) -> None:
    """Store ``account`` on ``target``, or clear it when there is no key."""
    target.simplefi_merchant_id = account.merchant_id if account else None
    target.simplefi_merchant_name = account.merchant_name if account else None
    target.simplefi_webhook_public_key = account.webhook_public_key if account else None


async def resolve_saved_simplefi_account(
    *,
    stored_key: str | None,
    new_key: str | None,
    key_in_request: bool,
    has_account: bool,
) -> tuple[bool, SimpleFIAccount | None]:
    """What a save does to the account stored next to an API key.

    Returns ``(changed, account)``: when ``changed`` is False the stored
    account stays as it is.

    - A new key must resolve, or the save fails (``SimpleFIAccountError``):
      a key SimpleFI rejects would otherwise only fail at a buyer's checkout.
    - A cleared key clears the account.
    - An unchanged key with no account yet (saved before accounts were
      looked up) is resolved on a best-effort basis, so a SimpleFI outage
      never blocks saving the rest of the form.
    """
    effective_key = new_key if key_in_request else stored_key
    if not effective_key:
        return stored_key is not None or has_account, None
    if effective_key != stored_key:
        return True, await run_in_threadpool(lookup_simplefi_account, effective_key)
    if has_account:
        return False, None
    try:
        return True, await run_in_threadpool(lookup_simplefi_account, effective_key)
    except SimpleFIAccountError:
        return False, None


def simplefi_account_http_error(exc: SimpleFIAccountError):
    """The response a save gets when its new API key does not resolve."""
    from fastapi import HTTPException, status

    if exc.rejected:
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "SimpleFi rejected this API key. Check that it was copied whole "
                "and that it belongs to the right SimpleFi account."
            ),
        )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Could not reach SimpleFi to check this API key. Try again shortly.",
    )
