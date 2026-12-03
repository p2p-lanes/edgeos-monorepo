"""Directory page cache, sync handlers and single-query total.

The cache may only reuse a page across callers of the same tenant after each
request has passed its own access checks, and privacy writes must drop the
popup's cached pages.
"""

import importlib
import inspect
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api.application.crud import applications_crud
from app.api.application.directory_cache import DirectoryCache
from app.api.human.models import Humans
from app.api.tenant.models import Tenants
from app.core.config import settings
from app.core.security import create_access_token
from tests.api.application.test_attendee_directory import (
    _application,
    _attendee,
    _category,
    _human,
    _popup,
    _product,
)

# The packages re-export their APIRouter as ``router``; load the modules.
application_router = importlib.import_module("app.api.application.router")
human_router = importlib.import_module("app.api.human.router")

TENANT = uuid.uuid4()


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _counting_compute(value: str):
    calls = []

    def compute() -> str:
        calls.append(value)
        return value

    return compute, calls


# ---------------------------------------------------------------------------
# DirectoryCache
# ---------------------------------------------------------------------------


def test_cache_reuses_a_page_until_it_expires() -> None:
    clock = FakeClock()
    cache = DirectoryCache(clock=clock)
    popup = uuid.uuid4()
    compute, calls = _counting_compute("page")

    assert cache.get_or_compute(TENANT, popup, (0, 10), 30, compute) == "page"
    assert cache.get_or_compute(TENANT, popup, (0, 10), 30, compute) == "page"
    assert len(calls) == 1

    clock.now += 31
    cache.get_or_compute(TENANT, popup, (0, 10), 30, compute)
    assert len(calls) == 2


def test_zero_ttl_never_caches() -> None:
    cache = DirectoryCache()
    popup = uuid.uuid4()
    compute, calls = _counting_compute("page")

    cache.get_or_compute(TENANT, popup, (0, 10), 0, compute)
    cache.get_or_compute(TENANT, popup, (0, 10), 0, compute)
    assert len(calls) == 2


def test_keys_separate_tenants_popups_and_params() -> None:
    cache = DirectoryCache()
    popup = uuid.uuid4()
    compute, calls = _counting_compute("page")

    cache.get_or_compute(TENANT, popup, (0, 10), 30, compute)
    cache.get_or_compute(uuid.uuid4(), popup, (0, 10), 30, compute)
    cache.get_or_compute(TENANT, uuid.uuid4(), (0, 10), 30, compute)
    cache.get_or_compute(TENANT, popup, (10, 10), 30, compute)
    assert len(calls) == 4


def test_invalidation_drops_only_that_popup() -> None:
    cache = DirectoryCache()
    popup, other = uuid.uuid4(), uuid.uuid4()
    compute, calls = _counting_compute("page")
    cache.get_or_compute(TENANT, popup, (0, 10), 30, compute)
    cache.get_or_compute(TENANT, other, (0, 10), 30, compute)

    cache.invalidate_popup(popup)

    cache.get_or_compute(TENANT, popup, (0, 10), 30, compute)
    cache.get_or_compute(TENANT, other, (0, 10), 30, compute)
    assert len(calls) == 3


def test_page_computed_across_an_invalidation_is_not_stored() -> None:
    cache = DirectoryCache()
    popup = uuid.uuid4()

    def stale_compute() -> str:
        # A privacy write lands while this page is being computed.
        cache.invalidate_popup(popup)
        return "stale"

    assert cache.get_or_compute(TENANT, popup, (0, 10), 30, stale_compute) == "stale"

    compute, calls = _counting_compute("fresh")
    assert cache.get_or_compute(TENANT, popup, (0, 10), 30, compute) == "fresh"
    assert len(calls) == 1


def test_cache_evicts_least_recently_used_beyond_capacity() -> None:
    cache = DirectoryCache(max_entries=2)
    popup = uuid.uuid4()
    compute, calls = _counting_compute("page")
    for skip in (0, 10, 20):
        cache.get_or_compute(TENANT, popup, (skip, 10), 30, compute)

    cache.get_or_compute(TENANT, popup, (20, 10), 30, compute)
    assert len(calls) == 3
    cache.get_or_compute(TENANT, popup, (0, 10), 30, compute)
    assert len(calls) == 4


# ---------------------------------------------------------------------------
# Endpoint behaviour with the cache enabled
# ---------------------------------------------------------------------------


@pytest.fixture
def directory_world(db: Session, tenant_a: Tenants) -> dict:
    """Andrea (main) and her spouse Scott Brylow, plus Carol on her own app."""
    popup = _popup(db, tenant_a)
    main = _category(db, popup, "main", is_primary=True)
    spouse = _category(db, popup, "spouse", is_primary=False)
    product = _product(db, popup, name="GA")

    andrea = _human(db, tenant_a, "Andrea", "Gallagher")
    scott = _human(db, tenant_a, "Scott", "Brylow")
    carol = _human(db, tenant_a, "Carol", "Roberts")
    andrea_app = _application(db, popup, andrea)
    return {
        "popup": popup,
        "andrea": _attendee(
            db, popup, andrea_app, andrea, main, tickets=1, product=product
        ),
        "scott": _attendee(
            db, popup, andrea_app, scott, spouse, tickets=1, product=product
        ),
        "carol": _attendee(
            db,
            popup,
            _application(db, popup, carol),
            carol,
            main,
            tickets=1,
            product=product,
        ),
    }


@pytest.fixture
def cache_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "DIRECTORY_CACHE_TTL_SECONDS", 30)


@pytest.fixture
def open_directory(db: Session, directory_world):
    popup = directory_world["popup"]
    popup.show_attendee_directory = True
    db.add(popup)
    db.commit()
    return directory_world


def _headers(human_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(subject=human_id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


def _entry(response, attendee_id: uuid.UUID) -> dict:
    assert response.status_code == 200, response.text
    return next(
        row for row in response.json()["results"] if row["id"] == str(attendee_id)
    )


def _rename(db: Session, human: Humans, first_name: str) -> None:
    human.first_name = first_name
    db.add(human)
    db.commit()


@pytest.mark.usefixtures("cache_enabled")
def test_privacy_setting_write_drops_the_cached_page(
    db: Session, client: TestClient, open_directory
) -> None:
    popup = open_directory["popup"]
    andrea = open_directory["andrea"]
    url = f"/api/v1/applications/my/directory/{popup.id}"
    headers = _headers(andrea.human_id)

    assert _entry(client.get(url, headers=headers), andrea.id)["first_name"] == "Andrea"
    _rename(db, andrea.human, "Andy")
    # Served from the cache: the rename is not visible yet.
    assert _entry(client.get(url, headers=headers), andrea.id)["first_name"] == "Andrea"

    response = client.put(
        f"/api/v1/humans/me/directory/{popup.id}",
        json={"listed": True, "shared_fields": ["last_name"]},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    entry = _entry(client.get(url, headers=headers), andrea.id)
    assert entry["first_name"] == "*"
    assert entry["last_name"] == "Gallagher"


@pytest.mark.usefixtures("cache_enabled")
def test_directory_value_write_drops_the_cached_page(
    db: Session, client: TestClient, open_directory
) -> None:
    popup = open_directory["popup"]
    popup.directory_fields = [
        {
            "id": "first_name",
            "label": "First name",
            "source": "human",
            "key": "first_name",
        },
        {
            "id": "community_role",
            "label": "Community role",
            "source": "attendee",
            "key": "community_role",
        },
    ]
    db.add(popup)
    db.commit()
    andrea = open_directory["andrea"]
    url = f"/api/v1/applications/my/directory/{popup.id}"
    headers = _headers(andrea.human_id)

    client.get(url, headers=headers)
    _rename(db, andrea.human, "Andy")

    response = client.put(
        f"/api/v1/applications/my/directory/{popup.id}/profile-data",
        json={"values": {"community_role": "Volunteer"}},
        headers=headers,
    )
    assert response.status_code == 200, response.text

    assert _entry(client.get(url, headers=headers), andrea.id)["first_name"] == "Andy"


@pytest.mark.usefixtures("cache_enabled")
def test_access_checks_run_before_a_cached_page_is_served(
    db: Session, client: TestClient, open_directory
) -> None:
    popup = open_directory["popup"]
    url = f"/api/v1/applications/my/directory/{popup.id}"
    headers = _headers(open_directory["andrea"].human_id)
    assert client.get(url, headers=headers).status_code == 200

    popup.show_attendee_directory = False
    db.add(popup)
    db.commit()

    assert client.get(url, headers=headers).status_code == 404


@pytest.mark.usefixtures("cache_enabled")
def test_cached_page_is_never_served_to_another_tenant(
    db: Session, client: TestClient, open_directory, tenant_b: Tenants
) -> None:
    popup = open_directory["popup"]
    url = f"/api/v1/applications/my/directory/{popup.id}"
    assert (
        client.get(url, headers=_headers(open_directory["andrea"].human_id)).status_code
        == 200
    )
    outsider = _human(db, tenant_b, "Olive", "Outsider")

    response = client.get(url, headers=_headers(outsider.id))

    assert response.status_code == 404
    assert "results" not in response.json()


@pytest.mark.usefixtures("cache_enabled")
def test_query_parameters_get_their_own_cached_page(
    client: TestClient, open_directory
) -> None:
    popup = open_directory["popup"]
    url = f"/api/v1/applications/my/directory/{popup.id}"
    headers = _headers(open_directory["andrea"].human_id)

    everyone = client.get(url, headers=headers).json()
    searched = client.get(url, params={"q": "Brylow"}, headers=headers).json()

    assert everyone["paging"]["total"] == 3
    assert searched["paging"]["total"] == 1
    assert searched["results"][0]["id"] == str(open_directory["scott"].id)


# ---------------------------------------------------------------------------
# Single-query total
# ---------------------------------------------------------------------------


def test_total_is_the_full_count_on_every_page(db: Session, directory_world) -> None:
    popup_id = directory_world["popup"].id
    _, total = applications_crud.find_directory(db, popup_id=popup_id)

    for skip in range(total):
        results, page_total = applications_crud.find_directory(
            db, popup_id=popup_id, skip=skip, limit=1
        )
        assert len(results) == 1
        assert page_total == total


def test_total_survives_a_page_past_the_end(db: Session, directory_world) -> None:
    popup_id = directory_world["popup"].id
    _, total = applications_crud.find_directory(db, popup_id=popup_id)

    results, page_total = applications_crud.find_directory(
        db, popup_id=popup_id, skip=total + 5, limit=10
    )

    assert results == []
    assert page_total == total == 3


def test_empty_directory_reports_zero(db: Session, directory_world) -> None:
    results, total = applications_crud.find_directory(
        db, popup_id=directory_world["popup"].id, q="nobody-matches-this"
    )
    assert results == []
    assert total == 0


# ---------------------------------------------------------------------------
# Sync handlers
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "handler",
    [
        application_router.list_attendees_directory,
        application_router.update_my_directory_values,
        application_router.get_my_directory_values,
        application_router.export_attendees_directory_csv,
        application_router.list_my_tickets,
        human_router.get_my_directory_settings,
        human_router.update_my_directory_settings,
    ],
)
def test_database_bound_handlers_run_in_the_threadpool(handler) -> None:
    # A coroutine handler would run these blocking DB calls on the event loop
    # and stall every other request served by the worker.
    assert not inspect.iscoroutinefunction(handler)
