"""GET /popups/portal/list costs the same number of queries however many
popups a tenant has: it is called on every portal load."""

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session

from app.core.security import create_access_token
from tests.api.popup._portal_list_seed import seed_portal_tenant

LIST_URL = "/api/v1/popups/portal/list"


def _statements(client: TestClient, db: Session, n_popups: int) -> list[str]:
    seeded = seed_portal_tenant(db, n_popups)
    token = create_access_token(subject=seeded.human.id, token_type="human")
    headers = {"Authorization": f"Bearer {token}", "Accept-Language": "es"}
    # Unmeasured first call: per-process caches (tenant credentials, engines)
    # warm up once and would skew whichever run goes first.
    assert client.get(LIST_URL, headers=headers).status_code == 200

    statements: list[str] = []

    def record(_conn, _cursor, statement, _params, _context, _executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        response = client.get(LIST_URL, headers=headers)
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    # Every open popup is listed, plus the ended ones the human took part in.
    assert len(response.json()) > len(seeded.open_ids)
    return statements


def test_query_count_does_not_grow_with_the_number_of_popups(
    client: TestClient, db: Session
) -> None:
    # Both have ended popups that no accepted application decides, so both
    # reach the ticket check.
    few = _statements(client, db, 8)
    many = _statements(client, db, 40)

    assert len(many) == len(few), (few, many)
    assert len(many) <= 10, many


def test_statements_stay_small(client: TestClient, db: Session) -> None:
    # The open/ended filters once inlined every known timezone as its own
    # parameter (~18 KB per statement): costly to build, send and parse.
    statements = _statements(client, db, 5)
    assert max(len(s) for s in statements) < 6000
