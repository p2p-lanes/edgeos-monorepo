import threading
import uuid
from collections.abc import Callable, Generator
from typing import TYPE_CHECKING, Annotated

from cachetools import LRUCache, TTLCache
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session, func, select

from app.api.shared.enums import UserRole
from app.core.db import engine
from app.core.security import (
    ApiKeyScope,
    HumanScope,
    TokenPayload,
    get_token_payload,
    resolve_access_token,
)

if TYPE_CHECKING:
    from app.api.human.schemas import AuthenticatedHuman
    from app.api.tenant.schemas import TenantPublic
    from app.api.user.schemas import UserPublic

# Cache authenticated users for 60 seconds to reduce DB round-trips
# Key: user_id (UUID), Value: UserPublic
# TTLCache is not thread-safe and this dependency runs in FastAPI's threadpool:
# every access must hold _user_cache_lock, or concurrent expiry can corrupt the
# cache and make every later insert raise KeyError in that worker.
_user_cache: TTLCache[uuid.UUID, "UserPublic"] = TTLCache(maxsize=1000, ttl=60)
_user_cache_lock = threading.Lock()


def invalidate_user_cache(user_id: uuid.UUID) -> None:
    """Call this when a user is modified/deleted to invalidate their cache entry."""
    with _user_cache_lock:
        _user_cache.pop(user_id, None)


def get_session() -> Generator[Session]:
    with Session(engine) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def fetch_authenticated_user(
    token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
    db: SessionDep,
    require_token_type: str | None = "user",
) -> "UserPublic":
    from app.api.user.models import Users
    from app.api.user.schemas import UserPublic

    # Check token type if specified
    if require_token_type and token_payload.token_type != require_token_type:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This endpoint requires a {require_token_type} token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id = uuid.UUID(token_payload.sub)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Check cache first
    with _user_cache_lock:
        cached = _user_cache.get(user_id)
    if cached is not None:
        return cached

    user = db.exec(select(Users).where(Users.id == user_id)).first()

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.deleted:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is deactivated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_public = UserPublic.model_validate(user)
    with _user_cache_lock:
        _user_cache[user_id] = user_public
    return user_public


def get_current_user(
    token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
    db: SessionDep,
) -> "UserPublic":
    """Resolve a backoffice user from a JWT session.

    API keys are rejected here, and therefore by every guard built on top of
    this one (CurrentAdmin, CurrentSuperadmin, TenantSession, ...). An API key
    acts with its scopes and its tenant, not with its owner's role, so admin
    API keys may only reach routes guarded by the scope-aware dependencies
    (CurrentAdminOrApiKey and friends), which resolve the user themselves.
    """
    if token_payload.via_api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires a JWT session; API keys are not accepted.",
        )
    return fetch_authenticated_user(token_payload, db)


# Which tenant each human belongs to. A human never changes tenant and ids are
# never reused, so an entry cannot go stale: it only names the tenant whose
# connection the human is then looked up on. The human row itself is read on
# every request (see get_current_human), so deleting a human takes effect at
# once. Same locking rule as _user_cache.
_human_tenant_cache: LRUCache[uuid.UUID, uuid.UUID] = LRUCache(maxsize=10_000)
_human_tenant_cache_lock = threading.Lock()


def _human_id(token_payload: TokenPayload) -> uuid.UUID:
    if token_payload.token_type != "human":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires a human token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return uuid.UUID(token_payload.sub)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _human_not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Human not found",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _human_tenant_id(db: Session, human_id: uuid.UUID) -> uuid.UUID:
    from app.api.human.models import Humans

    with _human_tenant_cache_lock:
        tenant_id = _human_tenant_cache.get(human_id)
    if tenant_id is not None:
        return tenant_id
    tenant_id = db.exec(select(Humans.tenant_id).where(Humans.id == human_id)).first()
    if tenant_id is None:
        raise _human_not_found()
    with _human_tenant_cache_lock:
        _human_tenant_cache[human_id] = tenant_id
    return tenant_id


def _portal_tenant_session(
    token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
) -> Generator[Session]:
    """The tenant-scoped session of the human the token names, not yet used.

    Shared by get_current_human and get_human_tenant_session (FastAPI resolves
    it once per request), so a portal route authenticates its human and does
    its work on one connection. The main database is only queried the first
    time a worker sees a human or a tenant, to learn the human's tenant and
    the tenant's credentials; a Session connects on its first query.
    """
    from app.api.shared.enums import CredentialType
    from app.core.tenant_db import tenant_connection_manager

    human_id = _human_id(token_payload)
    with Session(engine) as db:
        tenant_id = _human_tenant_id(db, human_id)
        cached_cred = tenant_connection_manager.get_credential(
            db, tenant_id, CredentialType.CRUD
        )
    if not cached_cred:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant credentials not configured",
        )

    tenant_engine = tenant_connection_manager.get_engine(
        tenant_id,
        CredentialType.CRUD,
        cached_cred.username,
        cached_cred.password,
    )

    # expire_on_commit=False: portal write routes build their response from the
    # in-memory object after commit. Re-reading expired attributes would issue a
    # post-commit SELECT that races with concurrent deletes and, under RLS, fails
    # with "Could not refresh instance".
    with Session(tenant_engine, expire_on_commit=False) as tenant_session:
        yield tenant_session


def _load_human(session: Session, human_id: uuid.UUID) -> "AuthenticatedHuman":
    from app.api.human.models import Humans
    from app.api.human.schemas import AuthenticatedHuman

    human = session.exec(select(Humans).where(Humans.id == human_id)).first()
    if not human:
        raise _human_not_found()
    authenticated = AuthenticatedHuman.model_validate(human)
    # Leave the route's session as if the lookup had not happened.
    session.expunge(human)
    return authenticated


def get_current_human(
    token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
    tenant_db: Annotated[Session, Depends(_portal_tenant_session)],
) -> "AuthenticatedHuman":
    """Authenticate the human a portal token names, on its tenant's connection.

    Read through row-level security, so the human must belong to the tenant
    the connection is scoped to. Nothing about the human is cached.
    """
    return _load_human(tenant_db, _human_id(token_payload))


def get_current_human_main_session(
    token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
    db: SessionDep,
) -> "AuthenticatedHuman":
    """get_current_human for routes that work on the main session.

    Looking the human up there keeps those routes on one connection instead
    of opening a tenant connection just to authenticate.
    """
    return _load_human(db, _human_id(token_payload))


_optional_oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/v1/auth/user/authenticate", auto_error=False
)


def get_optional_human(
    token: Annotated[str | None, Depends(_optional_oauth2_scheme)],
    db: SessionDep,
) -> "AuthenticatedHuman | None":
    """Resolve the portal human when a valid human token is present, else None.

    For public endpoints that stay open to anonymous callers but tailor their
    response to a known human (e.g. an already-redeemed invite preview points
    the redeemer at the portal instead of returning 410).
    """
    from app.api.human.models import Humans
    from app.api.human.schemas import AuthenticatedHuman

    if not token:
        return None
    try:
        payload = resolve_access_token(token)
    except Exception:  # noqa: BLE001 — optional auth: any bad token degrades to anonymous
        return None
    if payload.token_type != "human":
        return None
    try:
        human_id = uuid.UUID(payload.sub)
    except ValueError:
        return None
    human = db.exec(select(Humans).where(Humans.id == human_id)).first()
    return AuthenticatedHuman.model_validate(human) if human else None


def get_superadmin(
    current_user: Annotated["UserPublic", Depends(get_current_user)],
) -> "UserPublic":
    if current_user.role != UserRole.SUPERADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Superadmin access required",
        )
    return current_user


def get_admin(
    current_user: Annotated["UserPublic", Depends(get_current_user)],
) -> "UserPublic":
    if current_user.role not in [UserRole.SUPERADMIN, UserRole.ADMIN]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required",
        )
    return current_user


def get_operator(
    current_user: Annotated["UserPublic", Depends(get_current_user)],
) -> "UserPublic":
    if current_user.role not in [
        UserRole.SUPERADMIN,
        UserRole.ADMIN,
        UserRole.OPERATOR,
    ]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Operator access required",
        )
    return current_user


def require_write_permission(
    current_user: Annotated["UserPublic", Depends(get_current_user)],
) -> "UserPublic":
    if current_user.role not in [UserRole.SUPERADMIN, UserRole.ADMIN]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Write access requires admin role",
        )
    return current_user


def get_check_in_operator(
    current_user: Annotated["UserPublic", Depends(get_current_user)],
) -> "UserPublic":
    if current_user.role not in [
        UserRole.SUPERADMIN,
        UserRole.ADMIN,
        UserRole.OPERATOR,
        UserRole.CHECK_IN_CONTROLLER,
    ]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Check-in operator access required",
        )
    return current_user


CurrentUser = Annotated["UserPublic", Depends(get_current_user)]
CurrentHuman = Annotated["AuthenticatedHuman", Depends(get_current_human)]
CurrentHumanMainSession = Annotated[
    "AuthenticatedHuman", Depends(get_current_human_main_session)
]
OptionalHuman = Annotated["AuthenticatedHuman | None", Depends(get_optional_human)]
CurrentSuperadmin = Annotated["UserPublic", Depends(get_superadmin)]
CurrentAdmin = Annotated["UserPublic", Depends(get_admin)]
CurrentOperator = Annotated["UserPublic", Depends(get_operator)]
CurrentWriter = Annotated["UserPublic", Depends(require_write_permission)]
CurrentCheckInOperator = Annotated["UserPublic", Depends(get_check_in_operator)]


def get_admin_jwt_only(
    token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
    current_user: CurrentAdmin,
) -> "UserPublic":
    """Require an admin/superadmin JWT, never delegated API-key authority.

    Register as a router/route dependency so API keys are rejected before
    TenantSession can resolve a tenant from X-Tenant-Id.
    """
    if token_payload.via_api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires a JWT session; API keys are not accepted.",
        )
    return current_user


def get_operator_jwt_only(
    token_payload: Annotated["TokenPayload", Depends(get_token_payload)],
    current_user: Annotated["UserPublic", Depends(get_operator)],
) -> "UserPublic":
    """Like get_operator but explicitly rejects API-key tokens.

    Used for endpoints that are intentionally JWT-only by policy (e.g. PATCH
    /payments) — api-key callers receive 403 regardless of their scopes.
    """
    if token_payload.via_api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires a JWT session; API keys are not accepted.",
        )
    return current_user


CurrentOperatorJwtOnly = Annotated["UserPublic", Depends(get_operator_jwt_only)]


def get_check_in_operator_jwt_only(
    token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
    current_user: Annotated["UserPublic", Depends(get_check_in_operator)],
) -> "UserPublic":
    """Allow scanner/admin JWTs, but never delegate popup access to API keys."""
    if token_payload.via_api_key:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint requires a JWT session; API keys are not accepted.",
        )
    return current_user


CurrentCheckInOperatorJwtOnly = Annotated[
    "UserPublic", Depends(get_check_in_operator_jwt_only)
]


def get_current_tenant(
    db: SessionDep,
    x_tenant_id: Annotated[str, Header(alias="X-Tenant-Id")],
) -> "TenantPublic":
    from app.api.tenant.models import Tenants
    from app.api.tenant.schemas import TenantPublic

    try:
        tenant_id = uuid.UUID(x_tenant_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid tenant ID format",
        )

    tenant = db.exec(select(Tenants).where(Tenants.id == tenant_id)).first()

    if not tenant:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant not found",
        )

    if tenant.deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tenant is deactivated",
        )

    return TenantPublic.model_validate(tenant)


CurrentTenant = Annotated["TenantPublic", Depends(get_current_tenant)]


def require_active_tenant(db: Session, tenant_id: uuid.UUID) -> None:
    """Reject tenant-scoped access to a deleted organization.

    Soft-deleting a tenant also revokes its PostgreSQL credentials, so without
    this guard the request fails later with a misleading "credentials not
    configured" error instead of saying the organization is gone.
    """
    from app.api.tenant.models import Tenants

    tenant = db.get(Tenants, tenant_id)

    if tenant is None or tenant.deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This organization is no longer available",
        )


def get_tenant_session(
    current_user: CurrentUser,
    db: SessionDep,
    x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-Id")] = None,
) -> Generator[Session]:
    from app.api.shared.enums import CredentialType
    from app.core.tenant_db import tenant_connection_manager

    if current_user.role == UserRole.SUPERADMIN:
        if not x_tenant_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="X-Tenant-Id header required for superadmin access to tenant data",
            )

        try:
            tenant_id = uuid.UUID(x_tenant_id)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid tenant ID format",
            )

        require_active_tenant(db, tenant_id)

        cached_cred = tenant_connection_manager.get_credential(
            db, tenant_id, CredentialType.CRUD
        )

        if not cached_cred:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tenant credentials not configured",
            )

        tenant_engine = tenant_connection_manager.get_engine(
            tenant_id,
            CredentialType.CRUD,
            cached_cred.username,
            cached_cred.password,
        )

        with Session(tenant_engine) as tenant_session:
            yield tenant_session
        return

    if not current_user.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User has no tenant assigned",
        )

    require_active_tenant(db, current_user.tenant_id)

    credential_type = (
        CredentialType.READONLY
        if current_user.role == UserRole.VIEWER
        else CredentialType.CRUD  # CHECK_IN_CONTROLLER falls through to CRUD — required for ticket_events writes
    )

    cached_cred = tenant_connection_manager.get_credential(
        db, current_user.tenant_id, credential_type
    )

    if not cached_cred:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant credentials not configured",
        )

    tenant_engine = tenant_connection_manager.get_engine(
        current_user.tenant_id,
        credential_type,
        cached_cred.username,
        cached_cred.password,
    )

    with Session(tenant_engine) as tenant_session:
        yield tenant_session


TenantSession = Annotated[Session, Depends(get_tenant_session)]


def get_human_tenant_session(
    current_human: CurrentHuman,  # noqa: ARG001 — authenticates the human first
    tenant_db: Annotated[Session, Depends(_portal_tenant_session)],
) -> Session:
    """The tenant-scoped DB session (with RLS) for portal (human) routes.

    The same session get_current_human looked the human up on, so the route
    adds no connection of its own.
    """
    return tenant_db


HumanTenantSession = Annotated[Session, Depends(get_human_tenant_session)]


def get_current_portal_staff(
    current_human: CurrentHuman,
    db: SessionDep,
) -> "AuthenticatedHuman":
    """Authorize a portal human as backoffice staff, by email match.

    Some features (e.g. event admin notes) are staff-only but must be reachable
    from the portal, which authenticates Humans (no roles). We bridge the two
    identity systems by email: a logged-in human whose email matches a
    non-deleted backoffice User is treated as staff. The human already proved
    control of that email via OTP login, so the match is as trustworthy as the
    human session itself.

    A SUPERADMIN spans all tenants (their ``tenant_id`` is typically NULL), so a
    matching superadmin grants staff access in any tenant. Other roles are
    tenant-scoped: the User must belong to the human's tenant. Raises 403 when
    no matching User qualifies.
    """
    from app.api.user.models import Users

    candidates = db.exec(
        select(Users).where(
            func.lower(Users.email) == current_human.email.lower(),
            Users.deleted == False,  # noqa: E712
        )
    ).all()
    is_staff = any(
        user.role == UserRole.SUPERADMIN or user.tenant_id == current_human.tenant_id
        for user in candidates
    )
    if not is_staff:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This action is restricted to backoffice staff.",
        )
    return current_human


CurrentPortalStaff = Annotated["AuthenticatedHuman", Depends(get_current_portal_staff)]


# ---------------------------------------------------------------------------
# require_human_scope — portal scope guard (Block 4, task 4.2)
# ---------------------------------------------------------------------------


def require_human_scope(scope: HumanScope):
    """Return a dependency that enforces a specific HumanScope on portal routes.

    Pass conditions (REQ-SE-01 through REQ-SE-05):
      - ``portal:*`` in payload.scopes (explicit wildcard or grace-synthesised).
      - The exact requested ``scope`` is in payload.scopes.

    Raises HTTP 403 otherwise. Does NOT re-check JWT authenticity — additive on
    top of ``get_current_human``.

    The returned callable carries a ``scope`` attribute so the registry walker
    in ``app.api.access.introspection`` can introspect which scope each
    dependency enforces without inspecting closure cells.
    """

    def _guard(
        token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
    ) -> None:
        # API key callers are governed by _PAT_ROUTE_POLICIES in core.security
        # which enforces a route-specific api-key-side scope (e.g. rsvp:write).
        # Skipping the human-scope check here avoids requiring api keys to also
        # carry a portal:* scope they cannot meaningfully hold.
        if token_payload.via_api_key:
            return
        if "portal:*" in token_payload.scopes:
            return
        if scope in token_payload.scopes:
            return
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Your session does not have permission to access this resource. "
                f"Required scope: {scope}."
            ),
        )

    # Attach scope for introspection by register_scope_routes.
    _guard.scope = scope  # type: ignore[attr-defined]
    return _guard


# ---------------------------------------------------------------------------
# CurrentAdminOrApiKey — dual-auth guard for admin endpoints (Block 4, task 4.3)
# ---------------------------------------------------------------------------


def CurrentAdminOrApiKey(scope: ApiKeyScope):
    """Return a dependency that accepts admin JWTs or scoped admin api-keys.

    Path A — JWT admin:
      token_type="user", via_api_key=False, role in (ADMIN, SUPERADMIN).
      Scope is implicitly granted; role gates the whole catalog.

    Path B — Admin api-key:
      token_type="user", via_api_key=True, ``scope`` in payload.scopes.

    Anything else (human JWT, human api-key, unauthenticated) raises 403.
    """

    def _dep(
        token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
        db: "SessionDep",
    ) -> "UserPublic":
        if token_payload.token_type != "user":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This endpoint requires an admin session or an admin API key.",
            )

        if not token_payload.via_api_key:
            # Path A: JWT-authenticated user — enforce role.
            # Matches the former CurrentOperator gate: SUPERADMIN, ADMIN, OPERATOR.
            # CHECK_IN_CONTROLLER and VIEWER are excluded.
            user = fetch_authenticated_user(
                token_payload, db, require_token_type="user"
            )
            if user.role not in (
                UserRole.SUPERADMIN,
                UserRole.ADMIN,
                UserRole.OPERATOR,
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Admin access required.",
                )
            return user

        # Path B: admin-owned api-key — enforce scope.
        if scope not in token_payload.scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"API key lacks required scope: {scope}",
            )
        return fetch_authenticated_user(token_payload, db, require_token_type="user")

    return _dep


# ---------------------------------------------------------------------------
# get_admin_or_api_key_tenant_session — tenant session for dual-auth (4.4)
# ---------------------------------------------------------------------------


def get_admin_or_api_key_tenant_session(scope: ApiKeyScope):
    """Return a factory that yields a tenant-scoped Session.

    Resolves tenant_id:
      - api-key branch: from ``token_payload.api_key_tenant_id`` (set by
        ``_resolve_api_key`` for admin-owned keys — FLAG-2 fix).
      - JWT branch: delegates to ``get_tenant_session`` (existing logic —
        supports SUPERADMIN + X-Tenant-Id and regular admin).

    Design R-A1 note: the JWT branch uses ``yield from`` delegation to
    ``get_tenant_session``. FastAPI's generator lifecycle handles cleanup
    correctly because the outer generator itself is a generator (``yield from``
    propagates both ``send()`` and ``throw()`` so the inner generator's
    ``finally`` block still runs on request teardown).
    """

    def _dep(
        current_user: Annotated["UserPublic", Depends(CurrentAdminOrApiKey(scope))],
        token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
        db: "SessionDep",
        x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-Id")] = None,
    ) -> Generator[Session]:
        if token_payload.via_api_key:
            from app.api.shared.enums import CredentialType
            from app.core.tenant_db import tenant_connection_manager

            tenant_id = token_payload.api_key_tenant_id
            if tenant_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="API key has no tenant context.",
                )

            require_active_tenant(db, tenant_id)

            cached_cred = tenant_connection_manager.get_credential(
                db, tenant_id, CredentialType.CRUD
            )
            if not cached_cred:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Tenant credentials not configured",
                )

            tenant_engine = tenant_connection_manager.get_engine(
                tenant_id,
                CredentialType.CRUD,
                cached_cred.username,
                cached_cred.password,
            )
            with Session(tenant_engine) as tenant_session:
                yield tenant_session
        else:
            # JWT branch — delegate to the existing get_tenant_session logic.
            yield from get_tenant_session(current_user, db, x_tenant_id)

    return _dep


# ---------------------------------------------------------------------------
# CurrentCheckInOrApiKey — wider JWT gate for check-in-accessible routes
# ---------------------------------------------------------------------------


def CurrentCheckInOrApiKey(scope: ApiKeyScope):
    """Like CurrentAdminOrApiKey but also accepts CHECK_IN_CONTROLLER JWTs.

    Used for routes that scanners (check-in controllers) need read access to
    (e.g. GET /attendees) but that must still accept admin api-keys with the
    appropriate scope on the api-key path.
    """

    def _dep(
        token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
        db: "SessionDep",
    ) -> "UserPublic":
        if token_payload.token_type != "user":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This endpoint requires an admin session or an admin API key.",
            )

        if not token_payload.via_api_key:
            user = fetch_authenticated_user(
                token_payload, db, require_token_type="user"
            )
            if user.role not in (
                UserRole.SUPERADMIN,
                UserRole.ADMIN,
                UserRole.OPERATOR,
                UserRole.CHECK_IN_CONTROLLER,
            ):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Admin access required.",
                )
            return user

        # Api-key path: enforce scope.
        if scope not in token_payload.scopes:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"API key lacks required scope: {scope}",
            )
        return fetch_authenticated_user(token_payload, db, require_token_type="user")

    return _dep


def get_check_in_or_api_key_tenant_session(scope: ApiKeyScope):
    """Tenant session factory paired with CurrentCheckInOrApiKey."""

    def _dep(
        current_user: Annotated["UserPublic", Depends(CurrentCheckInOrApiKey(scope))],
        token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
        db: "SessionDep",
        x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-Id")] = None,
    ) -> Generator[Session]:
        if token_payload.via_api_key:
            from app.api.shared.enums import CredentialType
            from app.core.tenant_db import tenant_connection_manager

            tenant_id = token_payload.api_key_tenant_id
            if tenant_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="API key has no tenant context.",
                )

            require_active_tenant(db, tenant_id)

            cached_cred = tenant_connection_manager.get_credential(
                db, tenant_id, CredentialType.CRUD
            )
            if not cached_cred:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Tenant credentials not configured",
                )

            tenant_engine = tenant_connection_manager.get_engine(
                tenant_id,
                CredentialType.CRUD,
                cached_cred.username,
                cached_cred.password,
            )
            with Session(tenant_engine) as tenant_session:
                yield tenant_session
        else:
            yield from get_tenant_session(current_user, db, x_tenant_id)

    return _dep


# ---------------------------------------------------------------------------
# CurrentRoleOrApiKey — scope for API keys, the route's own role for JWTs
# ---------------------------------------------------------------------------


def CurrentRoleOrApiKey(
    scope: ApiKeyScope,
    jwt_guard: Callable[["UserPublic"], "UserPublic"] | None = None,
):
    """Accept admin API keys holding ``scope``, and JWTs passing ``jwt_guard``.

    CurrentAdminOrApiKey fixes the JWT roles to SUPERADMIN/ADMIN/OPERATOR. Use
    this one when a route opens to scoped API keys but must keep its existing
    JWT role rule: pass ``get_admin`` or ``get_operator``, or ``None`` for any
    backoffice user (the former CurrentUser).
    """
    key_guard = CurrentAdminOrApiKey(scope)

    def _dep(
        token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
        db: "SessionDep",
    ) -> "UserPublic":
        if token_payload.via_api_key:
            return key_guard(token_payload, db)
        user = fetch_authenticated_user(token_payload, db, require_token_type="user")
        return jwt_guard(user) if jwt_guard is not None else user

    return _dep


def get_role_or_api_key_tenant_session(
    scope: ApiKeyScope,
    jwt_guard: Callable[["UserPublic"], "UserPublic"] | None = None,
):
    """Tenant session paired with CurrentRoleOrApiKey.

    API keys get a session on the key's own tenant; JWTs get the usual
    get_tenant_session (X-Tenant-Id for superadmins, read-only for viewers).
    """
    key_session = get_admin_or_api_key_tenant_session(scope)

    def _dep(
        current_user: Annotated[
            "UserPublic", Depends(CurrentRoleOrApiKey(scope, jwt_guard))
        ],
        token_payload: Annotated[TokenPayload, Depends(get_token_payload)],
        db: "SessionDep",
        x_tenant_id: Annotated[str | None, Header(alias="X-Tenant-Id")] = None,
    ) -> Generator[Session]:
        yield from key_session(current_user, token_payload, db, x_tenant_id)

    return _dep


# ---------------------------------------------------------------------------
# Per-scope Annotated aliases (Block 4, task 4.5)
# Design R-A2: one alias pair per scope in ADMIN_API_KEY_SCOPES (~56 LOC).
# If this module grows past ~400 LOC, split into admin_scopes.py.
# ---------------------------------------------------------------------------

# events
AdminOrApiKey_EventsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("events:read"))
]
AdminOrApiKey_EventsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("events:write"))
]
AdminOrApiKeySession_EventsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("events:read"))
]
AdminOrApiKeySession_EventsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("events:write"))
]

# rsvp
AdminOrApiKey_RsvpWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("rsvp:write"))
]
AdminOrApiKeySession_RsvpWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("rsvp:write"))
]

# venues
AdminOrApiKey_VenuesWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("venues:write"))
]
AdminOrApiKeySession_VenuesWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("venues:write"))
]

# applications
AdminOrApiKey_ApplicationsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("applications:read"))
]
AdminOrApiKey_ApplicationsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("applications:write"))
]
AdminOrApiKeySession_ApplicationsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("applications:read"))
]
AdminOrApiKeySession_ApplicationsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("applications:write"))
]

# attendees
# Write routes: admin JWT or scoped api-key.
AdminOrApiKey_AttendeesRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("attendees:read"))
]
AdminOrApiKey_AttendeesWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("attendees:write"))
]
AdminOrApiKeySession_AttendeesRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("attendees:read"))
]
AdminOrApiKeySession_AttendeesWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("attendees:write"))
]
# Read routes with check-in controller access (scanners can list/get attendees).
CheckInOrApiKey_AttendeesRead = Annotated[
    "UserPublic", Depends(CurrentCheckInOrApiKey("attendees:read"))
]
CheckInOrApiKeySession_AttendeesRead = Annotated[
    Session, Depends(get_check_in_or_api_key_tenant_session("attendees:read"))
]

# humans
AdminOrApiKey_HumansRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("humans:read"))
]
AdminOrApiKey_HumansWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("humans:write"))
]
AdminOrApiKeySession_HumansRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("humans:read"))
]
AdminOrApiKeySession_HumansWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("humans:write"))
]

# groups
AdminOrApiKey_GroupsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("groups:read"))
]
AdminOrApiKey_GroupsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("groups:write"))
]
AdminOrApiKeySession_GroupsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("groups:read"))
]
AdminOrApiKeySession_GroupsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("groups:write"))
]

# products
AdminOrApiKey_ProductsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("products:read"))
]
AdminOrApiKey_ProductsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("products:write"))
]
AdminOrApiKeySession_ProductsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("products:read"))
]
AdminOrApiKeySession_ProductsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("products:write"))
]

# accommodations (lodging inventory: properties, room types, units, bookings)
AdminOrApiKey_AccommodationsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("accommodations:read"))
]
AdminOrApiKey_AccommodationsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("accommodations:write"))
]
AdminOrApiKeySession_AccommodationsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("accommodations:read"))
]
AdminOrApiKeySession_AccommodationsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("accommodations:write"))
]

# coupons
AdminOrApiKey_CouponsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("coupons:read"))
]
AdminOrApiKey_CouponsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("coupons:write"))
]
AdminOrApiKeySession_CouponsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("coupons:read"))
]
AdminOrApiKeySession_CouponsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("coupons:write"))
]

# forms
AdminOrApiKey_FormsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("forms:read"))
]
AdminOrApiKey_FormsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("forms:write"))
]
AdminOrApiKeySession_FormsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("forms:read"))
]
AdminOrApiKeySession_FormsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("forms:write"))
]

# payments (read-only; payments:write is intentionally excluded from the universe)
AdminOrApiKey_PaymentsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("payments:read"))
]
AdminOrApiKeySession_PaymentsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("payments:read"))
]

# tracks
AdminOrApiKey_TracksRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("tracks:read"))
]
AdminOrApiKey_TracksWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("tracks:write"))
]
AdminOrApiKeySession_TracksRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("tracks:read"))
]
AdminOrApiKeySession_TracksWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("tracks:write"))
]

# ticketing_steps
AdminOrApiKey_TicketingStepsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("ticketing_steps:read"))
]
AdminOrApiKey_TicketingStepsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("ticketing_steps:write"))
]
AdminOrApiKeySession_TicketingStepsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("ticketing_steps:read"))
]
AdminOrApiKeySession_TicketingStepsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("ticketing_steps:write"))
]

# translations
AdminOrApiKey_TranslationsRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("translations:read"))
]
AdminOrApiKey_TranslationsWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("translations:write"))
]
AdminOrApiKeySession_TranslationsRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("translations:read"))
]
AdminOrApiKeySession_TranslationsWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("translations:write"))
]


# badges
AdminOrApiKey_BadgesRead = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("badges:read"))
]
AdminOrApiKey_BadgesWrite = Annotated[
    "UserPublic", Depends(CurrentAdminOrApiKey("badges:write"))
]
AdminOrApiKeySession_BadgesRead = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("badges:read"))
]
AdminOrApiKeySession_BadgesWrite = Annotated[
    Session, Depends(get_admin_or_api_key_tenant_session("badges:write"))
]


# Scoped API-key access that keeps the route's own JWT role rule
# (see CurrentRoleOrApiKey). The prefix names the JWT rule: AdminOrApiKey_* here
# means ADMIN/SUPERADMIN only, unlike the CurrentAdminOrApiKey aliases above.

# audit logs (JWT: admin)
AdminOrApiKey_AuditLogsRead = Annotated[
    "UserPublic", Depends(CurrentRoleOrApiKey("audit_logs:read", get_admin))
]
AdminOrApiKeySession_AuditLogsRead = Annotated[
    Session,
    Depends(get_role_or_api_key_tenant_session("audit_logs:read", get_admin)),
]

# sales flows (JWT: operator)
OperatorOrApiKey_ProductsRead = Annotated[
    "UserPublic", Depends(CurrentRoleOrApiKey("products:read", get_operator))
]
OperatorOrApiKeySession_ProductsRead = Annotated[
    Session,
    Depends(get_role_or_api_key_tenant_session("products:read", get_operator)),
]

# application reviews (JWT: operator)
OperatorOrApiKey_ApplicationsRead = Annotated[
    "UserPublic", Depends(CurrentRoleOrApiKey("applications:read", get_operator))
]
OperatorOrApiKeySession_ApplicationsRead = Annotated[
    Session,
    Depends(get_role_or_api_key_tenant_session("applications:read", get_operator)),
]

# application and human comments (JWT: any backoffice user)
UserOrApiKey_ApplicationsRead = Annotated[
    "UserPublic", Depends(CurrentRoleOrApiKey("applications:read"))
]
UserOrApiKeySession_ApplicationsRead = Annotated[
    Session, Depends(get_role_or_api_key_tenant_session("applications:read"))
]
UserOrApiKey_HumansRead = Annotated[
    "UserPublic", Depends(CurrentRoleOrApiKey("humans:read"))
]
UserOrApiKeySession_HumansRead = Annotated[
    Session, Depends(get_role_or_api_key_tenant_session("humans:read"))
]


# DRY helper for scope-gated routes. Use directly in the route decorator's
# `dependencies=[...]` list instead of declaring a per-scope Annotated alias:
#
#   @router.get(
#       "/me",
#       summary="Get your profile",
#       dependencies=[needs("portal:profile:read")],
#   )
#   async def get_me(current_human: CurrentHuman, ...) -> HumanSelfPublic: ...
#
# The registry walker (app.api.access.introspection.register_scope_routes)
# auto-discovers each route's scope by inspecting its dependency tree, so
# adding or renaming a scope is a string change at the call site only.
def needs(scope: HumanScope):
    """Return a FastAPI Depends that enforces the given HumanScope."""
    return Depends(require_human_scope(scope))
