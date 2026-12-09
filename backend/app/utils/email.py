"""Email normalization shared by every identity table and lookup.

Emails identify humans, users and pending signups per tenant, and the unique
indexes on those tables are built on ``lower(email)``. Every write must store
the normalized form and every lookup must compare against it, otherwise two
spellings of the same address ("Ana@x.com" / "ana@x.com") become two people.

Pydantic validators on request schemas are not enough on their own: SQLModel
table models skip field validators on construction, so code that builds a row
directly (``Humans(email=...)``) bypasses them. ``register_email_normalization``
closes that gap at the ORM layer.
"""

from collections.abc import Iterable
from typing import Any, overload

from sqlalchemy import event, func
from sqlalchemy.sql.elements import ColumnElement


@overload
def normalize_email(value: str) -> str: ...


@overload
def normalize_email(value: None) -> None: ...


def normalize_email(value: str | None) -> str | None:
    """Return the canonical form of an email: surrounding whitespace stripped, lowercased."""
    if value is None:
        return None
    return value.strip().lower()


def email_equals(column: Any, value: str) -> ColumnElement[bool]:
    """Case-insensitive match of an email column against ``value``.

    Compares ``lower(column)`` so the lookup hits the ``lower(email)`` unique
    indexes and still matches legacy rows stored with uppercase letters.
    """
    return func.lower(column) == normalize_email(value)


def email_in(column: Any, values: Iterable[str]) -> ColumnElement[bool]:
    """Case-insensitive ``IN`` over an email column."""
    return func.lower(column).in_({normalize_email(v) for v in values})


def register_email_normalization(model: type, *attributes: str) -> None:
    """Normalize the given email attributes of ``model`` before every INSERT/UPDATE."""

    def _normalize(_mapper: Any, _connection: Any, target: Any) -> None:
        for attribute in attributes:
            value = getattr(target, attribute, None)
            if isinstance(value, str):
                normalized = normalize_email(value)
                if normalized != value:
                    setattr(target, attribute, normalized)

    event.listen(model, "before_insert", _normalize)
    event.listen(model, "before_update", _normalize)
