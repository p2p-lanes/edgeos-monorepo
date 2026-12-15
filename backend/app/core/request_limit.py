"""Cap the requests a worker processes at once.

Sync dependencies and handlers each take a threadpool slot only while they
run, and a request keeps its database connections between them. Without a
cap, requests in flight can outnumber the pool: every connection holder then
waits for a thread while every thread waits for a connection, until
``pool_timeout`` fails them. Admitting at most ``limit`` requests, before
routing, keeps queued requests from holding threads or connections, so the
pools (sized in config against this limit) can never run dry.
"""

import time
from weakref import WeakKeyDictionary

import anyio
from anyio.lowlevel import current_token
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.logging import record_queue_wait


class ConcurrencyLimitMiddleware:
    """Pure ASGI middleware: at most ``limit`` HTTP requests run at a time.

    Paths in ``exempt_paths`` skip the queue. The health check is exempt so a
    container under load still answers its probe instead of being restarted;
    it uses one connection and one thread, which the pool sizing leaves room for.
    """

    def __init__(
        self, app: ASGIApp, limit: int, exempt_paths: frozenset[str] = frozenset()
    ) -> None:
        self.app = app
        self.limit = limit
        self.exempt_paths = exempt_paths
        # One semaphore per event loop (tests run several loops in one process).
        self._semaphores: WeakKeyDictionary[object, anyio.Semaphore] = (
            WeakKeyDictionary()
        )

    def _semaphore(self) -> anyio.Semaphore:
        loop = current_token().native_token
        semaphore = self._semaphores.get(loop)
        if semaphore is None:
            semaphore = self._semaphores[loop] = anyio.Semaphore(self.limit)
        return semaphore

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].rstrip("/") in self.exempt_paths:
            await self.app(scope, receive, send)
            return
        queued_at = time.perf_counter()
        async with self._semaphore():
            record_queue_wait(time.perf_counter() - queued_at)
            await self.app(scope, receive, send)
