"""Portal requests authenticate their human on the tenant connection.

A portal route used to read the human on the main connection (checkout,
BEGIN, SELECT, ROLLBACK) and then do its work on a tenant connection that
set app.tenant_id inside each request's transaction. The human is now read
through row-level security on the route's own tenant connection, and
app.tenant_id is set once per connection. Nothing about the human is
cached: only which tenant it belongs to, which never changes.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.api.human.models import Humans
from app.api.shared.enums import CredentialType
from app.api.tenant.models import Tenants
from app.core.dependencies import users as user_deps
from app.core.security import create_access_token
from app.core.tenant_db import ensure_tenant_credentials, tenant_connection_manager


def _tenant_with_human(db: Session) -> tuple[Tenants, Humans]:
    suffix = uuid.uuid4().hex[:10]
    tenant = Tenants(name=f"Auth {suffix}", slug=f"auth-{suffix}")
    db.add(tenant)
    db.commit()
    db.refresh(tenant)
    ensure_tenant_credentials(db, tenant.id)
    human = Humans(tenant_id=tenant.id, email=f"auth-{suffix}@test.com")
    db.add(human)
    db.commit()
    db.refresh(human)
    return tenant, human


def _headers(human_id: uuid.UUID) -> dict[str, str]:
    token = create_access_token(subject=human_id, token_type="human")
    return {"Authorization": f"Bearer {token}"}


@contextmanager
def _statements_by_engine(main: Engine) -> Iterator[dict[str, list[str]]]:
    seen: dict[str, list[str]] = {"main": [], "tenant": []}

    def record(conn, _cursor, statement, _params, _context, _executemany):
        seen["main" if conn.engine is main else "tenant"].append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", record)


def _ticket_url() -> str:
    return f"/api/v1/humans/me/popups/{uuid.uuid4()}/has-active-ticket"


def test_a_portal_route_uses_one_connection(
    client: TestClient, db: Session, test_engine
) -> None:
    _, human = _tenant_with_human(db)
    headers = _headers(human.id)
    url = _ticket_url()
    assert client.get(url, headers=headers).status_code == 200  # warms caches

    with _statements_by_engine(test_engine) as seen:
        response = client.get(url, headers=headers)

    assert response.status_code == 200, response.text
    assert seen["main"] == []
    # The human, then the route's own query, on the tenant connection.
    assert len(seen["tenant"]) == 2, seen
    assert "FROM humans" in seen["tenant"][0]


def test_a_deleted_human_is_refused_at_once(client: TestClient, db: Session) -> None:
    _, human = _tenant_with_human(db)
    headers = _headers(human.id)
    url = _ticket_url()
    assert client.get(url, headers=headers).status_code == 200

    db.delete(human)
    db.commit()

    response = client.get(url, headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"] == "Human not found"
    assert client.get("/api/v1/humans/me", headers=headers).status_code == 401


def test_the_human_is_read_through_row_level_security(
    client: TestClient, db: Session
) -> None:
    """Even pointed at another tenant's connection, the lookup finds nobody."""
    _, human = _tenant_with_human(db)
    other_tenant, _ = _tenant_with_human(db)
    headers = _headers(human.id)
    with user_deps._human_tenant_cache_lock:
        user_deps._human_tenant_cache[human.id] = other_tenant.id
    try:
        response = client.get(_ticket_url(), headers=headers)
    finally:
        with user_deps._human_tenant_cache_lock:
            user_deps._human_tenant_cache.pop(human.id, None)
    assert response.status_code == 401


def test_unknown_humans_and_other_tokens_are_refused(client: TestClient) -> None:
    url = _ticket_url()

    assert client.get(url, headers=_headers(uuid.uuid4())).status_code == 401

    user_token = create_access_token(subject=uuid.uuid4(), token_type="user")
    response = client.get(url, headers={"Authorization": f"Bearer {user_token}"})
    assert response.status_code == 403


def test_main_session_routes_do_not_open_a_tenant_connection(
    client: TestClient, db: Session, test_engine
) -> None:
    _, human = _tenant_with_human(db)
    headers = _headers(human.id)
    assert client.get("/api/v1/groups/my/groups", headers=headers).status_code == 200

    with _statements_by_engine(test_engine) as seen:
        response = client.get("/api/v1/groups/my/groups", headers=headers)

    assert response.status_code == 200, response.text
    assert seen["tenant"] == []
    assert "FROM humans" in seen["main"][0]


def test_tenant_connections_keep_their_tenant_across_transactions(
    client: TestClient,  # noqa: ARG001 — points tenant engines at the test database
    db: Session,
) -> None:
    tenant, human = _tenant_with_human(db)
    cred = tenant_connection_manager.get_credential(db, tenant.id, CredentialType.CRUD)
    engine = tenant_connection_manager.get_engine(
        tenant.id, CredentialType.CRUD, cred.username, cred.password
    )
    setting = text("SELECT current_setting('app.tenant_id', true)")

    for _ in range(3):
        with Session(engine) as session:
            assert session.exec(setting).one()[0] == str(tenant.id)
            assert session.get(Humans, human.id) is not None
            session.rollback()
            assert session.exec(setting).one()[0] == str(tenant.id)
