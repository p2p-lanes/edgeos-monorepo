"""Portal popup payloads carry the timezone the gathering's days are read in.

The portal decides on its own whether a gathering has ended (profile stats and
history), and `end_date` is an inclusive day in the gathering's timezone, so the
payload must say which timezone that is: its event settings', UTC when unset.
"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.event_settings.models import EventSettings
from app.api.human.models import Humans
from app.api.popup.models import Popups
from app.api.tenant.models import Tenants
from app.core.security import create_access_token


def _popup(db: Session, tenant: Tenants, timezone: str | None) -> Popups:
    popup = Popups(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        name=f"Tz {uuid.uuid4().hex[:6]}",
        slug=f"tz-{uuid.uuid4().hex[:8]}",
        status="active",
        currency="USD",
    )
    db.add(popup)
    db.commit()
    if timezone is not None:
        db.add(EventSettings(tenant_id=tenant.id, popup_id=popup.id, timezone=timezone))
        db.commit()
    db.refresh(popup)
    return popup


def _token(db: Session, tenant: Tenants) -> dict[str, str]:
    human = Humans(
        id=uuid.uuid4(),
        tenant_id=tenant.id,
        email=f"tz-{uuid.uuid4().hex[:8]}@test.com",
    )
    db.add(human)
    db.commit()
    token = create_access_token(subject=human.id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


def test_portal_popup_payloads_carry_the_gathering_timezone(
    client: TestClient, db: Session, tenant_a: Tenants
) -> None:
    tokyo = _popup(db, tenant_a, "Asia/Tokyo")
    unset = _popup(db, tenant_a, None)
    headers = _token(db, tenant_a)

    # The list is capped, and other tests leave many active popups behind, so
    # the per-popup assertions go through the detail endpoint; the list only
    # has to carry the field.
    for extra in ({}, {"Accept-Language": "es"}):
        for popup, expected in ((tokyo, "Asia/Tokyo"), (unset, "UTC")):
            detail = client.get(
                f"/api/v1/popups/portal/{popup.slug}", headers={**headers, **extra}
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["timezone"] == expected

        listed = client.get("/api/v1/popups/portal/list", headers={**headers, **extra})
        assert listed.status_code == 200, listed.text
        assert all(p["timezone"] for p in listed.json())
