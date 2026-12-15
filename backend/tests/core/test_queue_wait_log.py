"""The access line reports the time a request waited for admission.

The total in "(Nms)" includes the wait behind ConcurrencyLimitMiddleware;
"queued=" is that wait on its own, so a slow endpoint can be told from one
that only waited in line.
"""

import asyncio
import re

import anyio
import httpx
from fastapi import FastAPI
from loguru import logger

from app.core.logging import RequestContextMiddleware
from app.core.request_limit import ConcurrencyLimitMiddleware

_LINE = re.compile(r"GET /slow -> 200 \(([\d.]+)ms\) ip=\S+(?: queued=([\d.]+)ms)?$")


def _app(limit: int | None) -> tuple[FastAPI, dict[str, anyio.Event]]:
    app = FastAPI()
    events: dict[str, anyio.Event] = {}

    @app.get("/slow")
    async def slow() -> str:
        await events["release"].wait()
        return "done"

    if limit is not None:
        app.add_middleware(
            ConcurrencyLimitMiddleware,  # type: ignore[arg-type]
            limit=limit,
        )
    # Added last, so outermost: as in app.main.
    app.add_middleware(RequestContextMiddleware)  # type: ignore[arg-type]
    return app, events


def _access_lines(app: FastAPI, events: dict[str, anyio.Event]) -> list[str]:
    lines: list[str] = []
    sink = logger.add(lambda m: lines.append(m.record["message"]), level="INFO")

    async def main() -> None:
        events["release"] = release = anyio.Event()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            first = asyncio.create_task(c.get("/slow"))
            await asyncio.sleep(0.05)
            second = asyncio.create_task(c.get("/slow"))
            await asyncio.sleep(0.2)
            release.set()
            await first
            await second

    try:
        asyncio.run(main())
    finally:
        logger.remove(sink)
    return [line for line in lines if _LINE.search(line)]


def test_access_line_reports_the_wait_for_admission() -> None:
    lines = _access_lines(*_app(limit=1))

    parsed = [_LINE.search(line).groups() for line in lines]  # type: ignore[union-attr]
    assert len(parsed) == 2
    waits = sorted(float(queued) for _, queued in parsed)
    # The first request was admitted at once; the second waited for it.
    assert waits[0] < 20
    assert waits[1] >= 150
    for total, queued in parsed:
        assert float(total) >= float(queued)


def test_access_line_has_no_wait_without_the_limit() -> None:
    lines = _access_lines(*_app(limit=None))

    assert len(lines) == 2
    assert all("queued=" not in line for line in lines)
