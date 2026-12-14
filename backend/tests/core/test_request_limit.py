"""The in-flight request limit keeps the database pool from running dry.

Sync dependencies and handlers each take a thread only while they run, and a
request keeps its connection in between. With more requests in flight than
connections plus threads, threads block on the pool while connection holders
wait for a thread, and requests fail with pool timeouts. Admitting requests
before routing prevents that.
"""

import asyncio
from collections.abc import Generator
from pathlib import Path
from typing import Annotated

import anyio
import anyio.to_thread
import httpx
import pytest
from fastapi import Depends, FastAPI
from pydantic import ValidationError
from sqlalchemy.pool import QueuePool
from sqlmodel import Session, create_engine, text

from app.core.config import Settings, settings
from app.core.request_limit import ConcurrencyLimitMiddleware


def _app(db_path: Path, limit: int | None) -> FastAPI:
    # One connection, no overflow, a short wait: exhaustion shows up fast.
    engine = create_engine(
        f"sqlite:///{db_path}",
        poolclass=QueuePool,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.3,
        connect_args={"check_same_thread": False},
    )

    def get_db() -> Generator[Session]:
        with Session(engine) as session:
            session.exec(text("SELECT 1"))  # takes the connection in the dependency
            yield session

    app = FastAPI()

    @app.get("/work")
    def work(db: Annotated[Session, Depends(get_db)]) -> int:
        return db.exec(text("SELECT 1")).one()[0]

    @app.get("/health-check")
    def health_check() -> str:
        return "ok"

    if limit is not None:
        app.add_middleware(
            ConcurrencyLimitMiddleware,  # type: ignore[arg-type]
            limit=limit,
            exempt_paths=frozenset({"/health-check"}),
        )
    return app


def _burst(app: FastAPI, requests: int) -> list[int]:
    async def main() -> list[int]:
        # One worker thread, like a saturated threadpool.
        anyio.to_thread.current_default_thread_limiter().total_tokens = 1
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            responses = await asyncio.gather(*(c.get("/work") for _ in range(requests)))
        return [r.status_code for r in responses]

    return asyncio.run(main())


def test_without_a_limit_requests_exhaust_the_pool(tmp_path: Path) -> None:
    statuses = _burst(_app(tmp_path / "db.sqlite", limit=None), requests=4)
    assert 500 in statuses  # pool timeouts: the failure the limit prevents


def test_limit_within_pool_and_threads_serves_every_request(tmp_path: Path) -> None:
    statuses = _burst(_app(tmp_path / "db.sqlite", limit=1), requests=8)
    assert statuses == [200] * 8


def test_exempt_path_skips_the_queue() -> None:
    app = FastAPI()
    events: dict[str, anyio.Event] = {}

    @app.get("/slow")
    async def slow() -> str:
        await events["release"].wait()
        return "done"

    @app.get("/health-check")
    async def health_check() -> str:
        return "ok"

    app.add_middleware(
        ConcurrencyLimitMiddleware,  # type: ignore[arg-type]
        limit=1,
        exempt_paths=frozenset({"/health-check"}),
    )

    async def main() -> tuple[int, bool, int]:
        events["release"] = release = anyio.Event()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            holder = asyncio.create_task(c.get("/slow"))
            queued = asyncio.create_task(c.get("/slow"))
            await asyncio.sleep(0.05)
            health = await asyncio.wait_for(c.get("/health-check/"), timeout=1)
            queued_waiting = not queued.done()
            release.set()
            await holder
            await queued
        return health.status_code, queued_waiting, (await queued).status_code

    health_status, queued_waiting, queued_status = asyncio.run(main())
    assert health_status in (200, 307)
    assert queued_waiting
    assert queued_status == 200


@pytest.mark.parametrize(
    "overrides",
    [
        {"MAX_CONCURRENT_REQUESTS": 20},  # threads and pools too small for it
        {"THREADPOOL_MAX_WORKERS": 2},
        {"DB_POOL_SIZE": 1, "DB_MAX_OVERFLOW": 0},
        {"TENANT_DB_POOL_SIZE": 1, "TENANT_DB_MAX_OVERFLOW": 0},
    ],
)
def test_settings_reject_a_budget_the_pools_cannot_serve(overrides: dict) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate({**settings.model_dump(), **overrides})


def test_default_budget_is_consistent() -> None:
    Settings.model_validate(settings.model_dump())
