"""Coupon redemption is atomic against the real database.

`use_coupon` once did a read-modify-write, so two concurrent checkouts could
both pass `current_uses < max_uses` and both redeem a single-use coupon. It now
runs one conditional UPDATE; these tests hold it to that with concurrent
sessions instead of inspecting the SQL it emits.
"""

import threading
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy import Engine
from sqlmodel import Session

from app.api.coupon.crud import coupons_crud
from app.api.coupon.models import Coupons
from app.api.popup.models import Popups
from tests._flow_helpers import coupon_flow_id


def _make_coupon(
    db: Session, popup: Popups, *, max_uses: int | None, current_uses: int = 0
) -> uuid.UUID:
    coupon = Coupons(
        id=uuid.uuid4(),
        tenant_id=popup.tenant_id,
        popup_id=popup.id,
        sales_flow_id=coupon_flow_id(db, popup.id),
        code=f"ATOMIC{uuid.uuid4().hex[:8]}".upper(),
        discount_value=10,
        max_uses=max_uses,
        current_uses=current_uses,
    )
    db.add(coupon)
    db.commit()
    return coupon.id


def _uses(db: Session, coupon_id: uuid.UUID) -> int:
    db.expire_all()
    return db.get(Coupons, coupon_id).current_uses


def _redeem_concurrently(
    engine: Engine, coupon_id: uuid.UUID, attempts: int
) -> tuple[int, list[int]]:
    """Redeem from ``attempts`` sessions at once; return (successes, error codes)."""
    barrier = threading.Barrier(attempts)
    lock = threading.Lock()
    successes = 0
    errors: list[int] = []

    def redeem() -> None:
        nonlocal successes
        with Session(engine) as session:
            barrier.wait()
            try:
                coupons_crud.use_coupon(session, coupon_id)
            except HTTPException as exc:
                session.rollback()
                with lock:
                    errors.append(exc.status_code)
            else:
                with lock:
                    successes += 1

    threads = [threading.Thread(target=redeem) for _ in range(attempts)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return successes, errors


def test_concurrent_redemptions_never_exceed_max_uses(
    db: Session, popup_tenant_a: Popups, test_engine: Engine
) -> None:
    coupon_id = _make_coupon(db, popup_tenant_a, max_uses=2)

    successes, errors = _redeem_concurrently(test_engine, coupon_id, attempts=6)

    assert successes == 2
    assert errors == [400] * 4
    assert _uses(db, coupon_id) == 2


def test_unlimited_coupon_counts_every_concurrent_use(
    db: Session, popup_tenant_a: Popups, test_engine: Engine
) -> None:
    coupon_id = _make_coupon(db, popup_tenant_a, max_uses=None)

    successes, errors = _redeem_concurrently(test_engine, coupon_id, attempts=5)

    assert (successes, errors) == (5, [])
    assert _uses(db, coupon_id) == 5


def test_redemption_can_be_rolled_back_by_the_caller(
    db: Session, popup_tenant_a: Popups, test_engine: Engine
) -> None:
    coupon_id = _make_coupon(db, popup_tenant_a, max_uses=1)

    with Session(test_engine) as session:
        coupons_crud.use_coupon(session, coupon_id, commit=False)
        session.rollback()

    assert _uses(db, coupon_id) == 0


def test_exhausted_coupon_is_rejected_and_rolls_back_the_callers_work(
    db: Session, popup_tenant_a: Popups, test_engine: Engine
) -> None:
    exhausted_id = _make_coupon(db, popup_tenant_a, max_uses=1, current_uses=1)
    other_id = _make_coupon(db, popup_tenant_a, max_uses=None)

    with Session(test_engine) as session:
        # Work the caller flushed before redeeming must not be committed by a
        # failed redemption.
        session.get(Coupons, other_id).current_uses = 7
        session.flush()
        with pytest.raises(HTTPException) as exc:
            coupons_crud.use_coupon(session, exhausted_id)
        session.rollback()

    assert exc.value.status_code == 400
    assert _uses(db, exhausted_id) == 1
    assert _uses(db, other_id) == 0


def test_missing_coupon_is_404(test_engine: Engine) -> None:
    with Session(test_engine) as session, pytest.raises(HTTPException) as exc:
        coupons_crud.use_coupon(session, uuid.uuid4())
    assert exc.value.status_code == 404
