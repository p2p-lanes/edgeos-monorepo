"""Charged amount of a SimpleFI payment request.

Every path that approves a one-shot SimpleFI payment (webhook, portal-return
confirmation, pending-payment sweeper) records ``Payments.amount_charged``
from the provider record through this single function, so the stored value
never depends on which path won the approval.
"""

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any


def _to_decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, int | float | str | Decimal):
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() else None


def payment_request_charged_amount(record: Mapping[str, Any]) -> Decimal | None:
    """Total the buyer was actually charged, in the request's fiat currency.

    SimpleFi merchants can configure signed per-rail price adjustments, so this
    can differ from the quoted Payment.amount. Card payments carry the adjusted
    fiat total in card_payment.price_details.final_amount; the request's legacy
    `amount` scalar mirrors the crypto-rail adjusted total. `amount_paid` is NOT
    usable for card checkouts — SimpleFi normalizes the discount back out of it.

    Returns None when the record does not carry a usable amount.
    """
    card_payment = record.get("card_payment")
    if isinstance(card_payment, Mapping):
        price_details = card_payment.get("price_details")
        if isinstance(price_details, Mapping):
            return _to_decimal(price_details.get("final_amount"))
    return _to_decimal(record.get("amount"))
