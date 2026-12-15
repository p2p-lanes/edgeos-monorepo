import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from loguru import logger
from pydantic import ValidationError
from sentry_sdk.integrations.loguru import LoggingLevels, LoguruIntegration
from sqlalchemy.exc import IntegrityError, ProgrammingError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

import app.models  # noqa: F401 - Register all models with SQLAlchemy
from app.api.router import api_router
from app.core.concurrency import configure_threadpool
from app.core.config import Environment, settings
from app.core.logging import RequestContextMiddleware, configure_logging
from app.core.rate_limit import RateLimitExceeded
from app.core.request_limit import ConcurrencyLimitMiddleware
from app.utils.checkout_preview import CHECKOUT_PREVIEW_TOKEN_HEADER

configure_logging()


def custom_generate_unique_id(route: APIRoute) -> str:
    return f"{route.tags[0]}-{route.name}"


if settings.SENTRY_DSN and settings.ENVIRONMENT == Environment.PRODUCTION:
    sentry_sdk.init(
        dsn=str(settings.SENTRY_DSN),
        environment=settings.ENVIRONMENT.value,
        traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
        enable_logs=True,
        send_default_pii=False,
        integrations=[
            LoguruIntegration(
                sentry_logs_level=LoggingLevels.INFO.value,
                level=LoggingLevels.INFO.value,
                event_level=LoggingLevels.ERROR.value,
            ),
        ],
    )


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_threadpool()
    yield


application = FastAPI(
    title=settings.PROJECT_NAME,
    generate_unique_id_function=custom_generate_unique_id,
    lifespan=lifespan,
)


@application.exception_handler(RateLimitExceeded)
def handle_rate_limit_exceeded(_: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"detail": "Too many requests", "retry_after": exc.retry_after},
        headers={"Retry-After": str(exc.retry_after)},
    )


@application.exception_handler(ValidationError)
def pydantic_validation_error(_: Request, exc: ValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": json.loads(exc.json())},
    )


@application.exception_handler(ProgrammingError)
def handle_rls_violation(_: Request, exc: ProgrammingError) -> JSONResponse:
    error_msg = str(exc.orig) if exc.orig else str(exc)
    if (
        "row-level security" in error_msg.lower()
        or "insufficient_privilege" in error_msg.lower()
    ):
        logger.warning(f"RLS policy violation: {error_msg}")
        return JSONResponse(
            status_code=status.HTTP_403_FORBIDDEN,
            content={"detail": "Access denied by security policy"},
        )
    raise exc


@application.exception_handler(IntegrityError)
def handle_integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
    error_msg = str(exc.orig) if exc.orig else str(exc)
    sqlstate = getattr(exc.orig, "sqlstate", None)
    diagnostics = getattr(exc.orig, "diag", None)
    if (
        sqlstate == "42501"
        or "row-level security" in error_msg.lower()
        or "insufficient_privilege" in error_msg.lower()
    ):
        response_status = status.HTTP_403_FORBIDDEN
        detail = "Access denied by security policy"
        category = "security_policy"
    elif sqlstate == "23505":
        response_status = status.HTTP_409_CONFLICT
        detail = "A record with this data already exists"
        category = "unique_constraint"
    elif sqlstate == "23503":
        response_status = status.HTTP_404_NOT_FOUND
        detail = "Referenced record not found"
        category = "foreign_key"
    elif sqlstate == "23514":
        response_status = status.HTTP_422_UNPROCESSABLE_ENTITY
        detail = "Invalid field value"
        category = "check_constraint"
    else:
        response_status = status.HTTP_400_BAD_REQUEST
        detail = "Data integrity error"
        category = "other"

    # The driver diagnostics identify the failed constraint without logging the
    # statement, parameters, or PostgreSQL DETAIL (which may contain user data).
    logger.log(
        "ERROR" if category == "other" else "WARNING",
        "Integrity error category={} sqlstate={} schema={} table={} constraint={} method={} path={}",
        category,
        sqlstate or "-",
        getattr(diagnostics, "schema_name", None) or "-",
        getattr(diagnostics, "table_name", None) or "-",
        getattr(diagnostics, "constraint_name", None) or "-",
        request.method,
        request.url.path,
    )
    return JSONResponse(
        status_code=response_status,
        content={"detail": detail},
    )


@application.exception_handler(StarletteHTTPException)
def handle_http_exception(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    """Log the detail returned to the client for every raised HTTPException.

    Without this, a raised ``HTTPException`` (e.g. 403 "Application must be
    accepted before purchasing products") leaves only a bare status code in the
    access log, so a real user report cannot be traced. 4xx are logged at
    WARNING, 5xx at ERROR. The response shape matches Starlette's default
    handler so clients see no change.
    """
    log = logger.warning if exc.status_code < 500 else logger.error
    log(
        "{} {} -> {}: {}",
        request.method,
        request.url.path,
        exc.status_code,
        exc.detail,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail},
        headers=getattr(exc, "headers", None),
    )


# Middleware added last runs outermost. Request order, outside in:
# RequestContext -> GZip -> CORS -> ConcurrencyLimit -> routes.

# Admits MAX_CONCURRENT_REQUESTS requests at a time, so queued requests hold
# no thread or database connection (see app.core.request_limit). Inside the
# request-context middleware so access logs include time spent queued.
application.add_middleware(
    ConcurrencyLimitMiddleware,  # type: ignore[arg-type]
    limit=settings.MAX_CONCURRENT_REQUESTS,
    exempt_paths=frozenset({"/health-check"}),
)

# Outside the request limit: preflights are answered here without waiting
# for the request in flight. Every cross-origin API call from the apps sends
# one (Authorization and X-Tenant-Id are not CORS-safelisted headers), so
# inside the limit each call queued twice behind the one in flight.
# ``max_age`` lets browsers reuse a preflight for two hours, the most
# Chrome honours (Firefox allows 24 h); Starlette's default is 10 minutes.
application.add_middleware(
    CORSMiddleware,  # type: ignore[arg-type]
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-Tenant-Id",
        "Accept-Language",
        # Browser-based external checkouts (the headless SDK) authenticate the
        # popup with this header; it must be allowed through CORS preflight or
        # every cross-origin request is blocked before it reaches the API.
        "X-EdgeOS-Publishable-Key",
        # The backoffice's live preview loads the portal checkout in an iframe,
        # which reads the runtime cross-origin with this header. Same rule: not
        # listed here, the preflight fails and the preview never loads.
        CHECKOUT_PREVIEW_TOKEN_HEADER,
    ],
    max_age=7200,
)

# Compress responses for clients that advertise gzip support. Event/calendar
# payloads are large and highly repetitive JSON/ICS — e.g. a popup's public
# .ics feed measured ~310 KB uncompressed, ~100 KB gzipped (~68% smaller) — and
# the API previously sent everything uncompressed, so transfer time dominated
# page load on slower connections. ``minimum_size`` skips tiny responses
# (health checks, CORS preflights, error bodies) where compression isn't worth
# the overhead; ``compresslevel=6`` is the usual ratio/CPU sweet spot (vs
# Starlette's default 9). Starlette adds ``Vary: Accept-Encoding``, rewrites
# Content-Length, and skips responses that already carry ``Content-Encoding``
# or are Server-Sent Events (``text/event-stream``). Note: it does not skip by
# content type otherwise, so already-compressed binaries (e.g. the invoice PDF
# download) get re-gzipped — wasteful but harmless, and those endpoints are
# rare. Added before RequestContextMiddleware so that middleware stays outermost.
application.add_middleware(
    GZipMiddleware,  # type: ignore[arg-type]
    minimum_size=1000,
    compresslevel=6,
)

# Outermost middleware: assigns a request_id, binds it to all logs in the
# request, and emits one structured access line per request.
application.add_middleware(RequestContextMiddleware)  # type: ignore[arg-type]


@application.get("/health-check", tags=["utils"], include_in_schema=False)
def health_check():
    from sqlmodel import Session, text

    from app.core.db import engine

    try:
        with Session(engine) as session:
            session.exec(text("SELECT 1"))
        return {"status": "healthy"}
    except Exception:
        logger.error("Health check failed: database unreachable")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unhealthy", "detail": "Database unreachable"},
        )


application.include_router(api_router, prefix=settings.API_V1_STR)

# Populate the scope-routes registry AFTER all routes are registered.
# This must run at module import time (not inside a startup event) so that
# the registry is available for the first request.
from app.api.access.introspection import register_scope_routes  # noqa: E402

register_scope_routes(application)
