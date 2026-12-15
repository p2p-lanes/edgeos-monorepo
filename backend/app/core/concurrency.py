"""Bridge between sync route handlers and async helpers.

Route handlers declared with ``def`` run in AnyIO's worker threadpool, so their
blocking work (SQLModel sessions, sync HTTP clients) never stalls the event
loop. A few helpers they call are coroutines (SMTP via aiosmtplib, async httpx,
image ingestion); ``run_async`` runs those on the event loop and blocks only the
calling worker thread until they finish.
"""

import asyncio
import functools
from collections.abc import Awaitable, Callable
from typing import Any, ParamSpec, TypeVar

import anyio.from_thread
import anyio.to_thread

from app.core.config import settings

P = ParamSpec("P")
T = TypeVar("T")


def _in_worker_thread() -> bool:
    """Return True when called from a thread started by ``anyio.to_thread``."""
    try:
        anyio.from_thread.check_cancelled()
    except RuntimeError:
        return False
    return True


def run_async(
    func: Callable[P, Awaitable[T]], /, *args: P.args, **kwargs: P.kwargs
) -> T:
    """Run ``func(*args, **kwargs)`` to completion from synchronous code.

    In a worker thread (a sync route handler or dependency) the coroutine runs
    on the request's event loop and its context, so request-scoped log fields
    still apply. Elsewhere (CLI jobs, tests calling a helper directly) it runs
    on a fresh event loop. Calling it from the event loop thread itself is a
    bug: that code should ``await`` instead.
    """
    call: Callable[[], Awaitable[T]] = functools.partial(func, *args, **kwargs)
    if _in_worker_thread():
        return anyio.from_thread.run(call)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(_await(call))
    raise RuntimeError("run_async() called from the event loop; await instead")


async def _await(call: Callable[[], Awaitable[Any]]) -> Any:
    return await call()


def configure_threadpool() -> None:
    """Size AnyIO's default thread limiter for the running event loop.

    Sync handlers, sync dependencies and run_in_threadpool all share this
    limiter (AnyIO's default is 40). It is capped so requests in flight cannot
    ask for more database connections than the pools are sized for.
    """
    limiter = anyio.to_thread.current_default_thread_limiter()
    limiter.total_tokens = settings.THREADPOOL_MAX_WORKERS
