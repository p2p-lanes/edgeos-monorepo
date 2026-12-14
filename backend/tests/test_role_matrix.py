"""Role x endpoint access matrix for the backoffice API.

Each row is one rule: a role calling an endpoint gets a given status. Rows
only check the role gate. Tests that also check payloads, side effects or
404 no-leak parity stay next to their feature (test_scanner_auth_role.py,
test_operator_role.py, test_event_settings_access.py, test_rls.py,
api/popup/test_check_in_privacy.py).

Roles: SUPERADMIN > ADMIN > OPERATOR > VIEWER for the backoffice;
CHECK_IN_CONTROLLER is the scanner role and only reaches check-in routes.

Path and body placeholders are resolved per test: {id} is a random UUID,
{popup} / {other_tenant_popup} are popups of tenant A / tenant B, {tenant}
is tenant A, {admin_user} is tenant A's admin, {peer_operator} is a second
OPERATOR in tenant A and {email} is a fresh address.
"""

import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.shared.enums import UserRole
from app.api.user.models import Users
from tests._role_assertions import (
    assert_authorized,
    assert_forbidden,
    assert_not_forbidden,
)

TOKENS = {
    "superadmin": "superadmin_token",
    "admin": "admin_token_tenant_a",
    "operator": "operator_token_tenant_a",
    "viewer": "viewer_token_tenant_a",
    "check_in_controller": "check_in_controller_token_tenant_a",
}

# The call gets past the role gate; what follows depends on data (a random id
# may 404), so only "not 403 and not 5xx" is asserted.
PASSES_GATE = "passes-gate"


def _peer_operator(request: pytest.FixtureRequest) -> uuid.UUID:
    db = request.getfixturevalue("db")
    operator = request.getfixturevalue("operator_user_tenant_a")
    peer = Users(
        email=f"peer-op-{uuid.uuid4().hex[:6]}@test.com",
        role=UserRole.OPERATOR,
        tenant_id=operator.tenant_id,
    )
    db.add(peer)
    db.commit()
    db.refresh(peer)
    return peer.id


_RESOLVERS: dict[str, Callable[[pytest.FixtureRequest], Any]] = {
    "id": lambda request: uuid.uuid4(),
    "email": lambda request: f"role-matrix-{uuid.uuid4().hex[:8]}@test.com",
    "popup": lambda request: request.getfixturevalue("popup_tenant_a").id,
    "other_tenant_popup": lambda request: request.getfixturevalue("popup_tenant_b").id,
    "tenant": lambda request: request.getfixturevalue("tenant_a").id,
    "admin_user": lambda request: request.getfixturevalue("admin_user_tenant_a").id,
    "peer_operator": _peer_operator,
}


class _Placeholders(dict):
    """Resolves each placeholder on first use, so rows only pull the fixtures they need."""

    def __init__(self, request: pytest.FixtureRequest) -> None:
        super().__init__()
        self.request = request

    def __missing__(self, key: str) -> str:
        value = str(_RESOLVERS[key](self.request))
        self[key] = value
        return value


def _fill(value: Any, placeholders: _Placeholders) -> Any:
    if isinstance(value, str):
        return value.format_map(placeholders)
    if isinstance(value, dict):
        return {k: _fill(v, placeholders) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, placeholders) for v in value]
    return value


def _check(
    client: TestClient,
    request: pytest.FixtureRequest,
    role: str,
    method: str,
    path: str,
    expected: int | str,
    body: dict | None,
) -> None:
    placeholders = _Placeholders(request)
    url = "/api/v1" + _fill(path, placeholders)
    json = _fill(body, placeholders)
    token = request.getfixturevalue(TOKENS[role])
    if expected == 403:
        assert_forbidden(client, method, url, token, json=json)
    elif expected == PASSES_GATE:
        assert_not_forbidden(client, method, url, token, json=json)
    else:
        assert_authorized(
            client, method, url, token, json=json, expected_status=expected
        )


def case(
    role: str, method: str, path: str, expected: int | str, body: dict | None = None
) -> Any:
    return pytest.param(
        role, method, path, expected, body, id=f"{role}-{method}-{path}"
    )


MATRIX_ARGS = "role, method, path, expected, body"


# ---------------------------------------------------------------------------
# Backoffice reads: ADMIN and OPERATOR only. VIEWER and CHECK_IN_CONTROLLER
# are rejected even on reads.
# ---------------------------------------------------------------------------

_ADMIN_READS = {
    "/applications": 200,
    "/applications/{id}": PASSES_GATE,
    "/humans": 200,
    "/humans/{id}": PASSES_GATE,
    "/dashboard/stats?popup_id={id}": PASSES_GATE,
    "/dashboard/enriched?popup_id={id}": PASSES_GATE,
    "/events": 200,
    "/events/{id}": PASSES_GATE,
    "/events/{id}/invitations": PASSES_GATE,
    "/events/{id}/ics": PASSES_GATE,
    "/applications/{id}/reviews": PASSES_GATE,
    "/applications/{id}/reviews/summary": PASSES_GATE,
    "/popups/{id}/reviewers": PASSES_GATE,
}

_AVAILABILITY_BODY = {
    "venue_id": "{id}",
    "start_at": "2025-01-01T10:00:00Z",
    "end_at": "2025-01-01T12:00:00Z",
}

BACKOFFICE_READS = [
    *(
        case(role, "GET", path, 403)
        for path in _ADMIN_READS
        for role in ("viewer", "check_in_controller")
    ),
    *(case("admin", "GET", path, expected) for path, expected in _ADMIN_READS.items()),
    case("operator", "GET", "/applications", 200),
    case("operator", "GET", "/events", 200),
    case("operator", "GET", "/dashboard/stats?popup_id={id}", PASSES_GATE),
    case("operator", "GET", "/applications/{id}/reviews", PASSES_GATE),
    case("viewer", "POST", "/events/check-availability", 403, _AVAILABILITY_BODY),
    case(
        "check_in_controller",
        "POST",
        "/events/check-availability",
        403,
        _AVAILABILITY_BODY,
    ),
]


@pytest.mark.parametrize(MATRIX_ARGS, BACKOFFICE_READS)
def test_backoffice_reads_by_role(
    client: TestClient,
    request: pytest.FixtureRequest,
    role: str,
    method: str,
    path: str,
    expected: int | str,
    body: dict | None,
) -> None:
    _check(client, request, role, method, path, expected, body)


# ---------------------------------------------------------------------------
# Writes. Operational writes (invitations) are open to OPERATOR; structural
# settings (approval strategy, event settings, base field configs) need ADMIN;
# creating humans directly is SUPERADMIN-only; VIEWER never writes.
# ---------------------------------------------------------------------------

_HUMAN_BODY = {"email": "{email}"}
_INVITE_BODY = {"emails": ["test@test.com"]}
_STRATEGY_BODY = {"strategy_type": "single_reviewer"}
_SETTINGS_BODY = {"popup_id": "{popup}", "timezone": "America/Los_Angeles"}

WRITES = [
    *(
        case(role, "POST", "/humans", 403, _HUMAN_BODY)
        for role in ("viewer", "check_in_controller", "operator", "admin")
    ),
    case("viewer", "POST", "/events/{id}/invitations", 403, _INVITE_BODY),
    case("check_in_controller", "POST", "/events/{id}/invitations", 403, _INVITE_BODY),
    case("operator", "POST", "/events/{id}/invitations", PASSES_GATE, _INVITE_BODY),
    case("operator", "POST", "/popups/{id}/approval-strategy", 403, _STRATEGY_BODY),
    case("operator", "PATCH", "/popups/{id}/approval-strategy", 403, _STRATEGY_BODY),
    case("operator", "DELETE", "/popups/{id}/approval-strategy", 403),
    case("operator", "PUT", "/event-settings/{popup}", 403, _SETTINGS_BODY),
    case("viewer", "PUT", "/event-settings/{popup}", 403, _SETTINGS_BODY),
    case(
        "viewer",
        "PATCH",
        "/event-settings/{popup}",
        403,
        {"timezone": "America/Los_Angeles"},
    ),
    case("operator", "PATCH", "/base-field-configs/{id}", 403, {"label": "x"}),
    case(
        "viewer",
        "POST",
        "/popups",
        403,
        {"name": "Viewer Popup {id}", "tenant_id": "{tenant}"},
    ),
    case("viewer", "PATCH", "/popups/{popup}", 403, {"name": "Updated by Viewer"}),
    case("viewer", "DELETE", "/popups/{popup}", 403),
]


@pytest.mark.parametrize(MATRIX_ARGS, WRITES)
def test_writes_by_role(
    client: TestClient,
    request: pytest.FixtureRequest,
    role: str,
    method: str,
    path: str,
    expected: int | str,
    body: dict | None,
) -> None:
    _check(client, request, role, method, path, expected, body)


# ---------------------------------------------------------------------------
# Scanner and popup reads. Check-in routes accept CHECK_IN_CONTROLLER and
# reject VIEWER. The full popup (with its payment configuration) is for
# backoffice JWTs only: CHECK_IN_CONTROLLER reads the scanner projection.
# ---------------------------------------------------------------------------

SCANNER_AND_POPUP_READS = [
    case("viewer", "POST", "/attendees/check-in/SARTEST001", 403, {"source": "qr"}),
    case("check_in_controller", "GET", "/attendees", PASSES_GATE),
    case("viewer", "GET", "/attendees", 403),
    case("check_in_controller", "GET", "/check-ins", PASSES_GATE),
    case("viewer", "GET", "/check-ins", 403),
    case("viewer", "GET", "/popups/check-in/list", 403),
    case("viewer", "GET", "/popups/check-in/{popup}", 403),
    *(
        case(role, "GET", path, 403)
        for path in ("/popups", "/popups/{popup}")
        for role in ("viewer", "check_in_controller")
    ),
    case("viewer", "GET", "/popups/{other_tenant_popup}", 403),
]


@pytest.mark.parametrize(MATRIX_ARGS, SCANNER_AND_POPUP_READS)
def test_scanner_and_popup_reads_by_role(
    client: TestClient,
    request: pytest.FixtureRequest,
    role: str,
    method: str,
    path: str,
    expected: int | str,
    body: dict | None,
) -> None:
    _check(client, request, role, method, path, expected, body)


# ---------------------------------------------------------------------------
# User management. Every role can read /users/me. A user can only create,
# edit or delete users with a role strictly below their own; VIEWER and
# CHECK_IN_CONTROLLER cannot manage users at all.
# ---------------------------------------------------------------------------

USER_ROUTES = [
    case("viewer", "GET", "/users/me", 200),
    case("check_in_controller", "GET", "/users/me", 200),
    case("operator", "DELETE", "/users/{admin_user}", 403),
    case("operator", "PATCH", "/users/{admin_user}", 403, {"full_name": "Mallory"}),
    case("operator", "DELETE", "/users/{peer_operator}", 403),
]


@pytest.mark.parametrize(MATRIX_ARGS, USER_ROUTES)
def test_user_routes_by_role(
    client: TestClient,
    request: pytest.FixtureRequest,
    role: str,
    method: str,
    path: str,
    expected: int | str,
    body: dict | None,
) -> None:
    _check(client, request, role, method, path, expected, body)


USER_CREATION = [
    pytest.param(actor, target, expected, id=f"{actor}-creates-{target}")
    for actor, target, expected in [
        ("admin", "check_in_controller", 201),
        ("admin", "superadmin", 403),
        ("operator", "viewer", 201),
        ("operator", "check_in_controller", 201),
        ("operator", "operator", 403),
        ("operator", "admin", 403),
        ("operator", "superadmin", 403),
        ("viewer", "viewer", 403),
        ("check_in_controller", "viewer", 403),
    ]
]


@pytest.mark.parametrize("actor, target, expected", USER_CREATION)
def test_user_creation_respects_role_hierarchy(
    client: TestClient,
    request: pytest.FixtureRequest,
    actor: str,
    target: str,
    expected: int,
) -> None:
    response = client.post(
        "/api/v1/users",
        headers={"Authorization": f"Bearer {request.getfixturevalue(TOKENS[actor])}"},
        json={"email": f"new-{target}-{uuid.uuid4().hex[:6]}@test.com", "role": target},
    )
    assert response.status_code == expected, response.text
    if expected == 201:
        assert response.json()["role"] == target
