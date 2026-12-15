"""Route handlers must not block the event loop with sync work.

An ``async def`` handler or dependency runs on the event loop, so a blocking
SQLModel session call inside it stalls every other request on the worker.
Plain ``def`` handlers run in the threadpool instead. These tests keep it so.
"""

import ast
import asyncio
import inspect
import textwrap
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute
from sqlalchemy import event
from sqlmodel import create_engine

import app.core.db
from app.main import application


def _awaits_something(func: Callable[..., Any]) -> bool:
    """True if the function's own body awaits, ignoring nested functions."""
    source = textwrap.dedent(inspect.getsource(inspect.unwrap(func)))
    node = ast.parse(source).body[0]
    assert isinstance(node, ast.AsyncFunctionDef)
    stack: list[ast.AST] = list(node.body)
    while stack:
        current = stack.pop()
        if isinstance(current, (ast.Await, ast.AsyncWith, ast.AsyncFor)):
            return True
        stack.extend(
            child
            for child in ast.iter_child_nodes(current)
            if not isinstance(
                child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
            )
        )
    return False


def _is_async(call: Callable[..., Any]) -> bool:
    return inspect.iscoroutinefunction(call) or inspect.isasyncgenfunction(call)


def _dependency_calls(dependant: Dependant) -> Iterator[Callable[..., Any]]:
    for sub in dependant.dependencies:
        if sub.call is not None:
            yield sub.call
        yield from _dependency_calls(sub)


def _api_routes() -> list[APIRoute]:
    return [route for route in application.routes if isinstance(route, APIRoute)]


def test_async_route_handlers_await_something() -> None:
    offenders = sorted(
        f"{route.endpoint.__module__}.{route.endpoint.__name__}"
        for route in _api_routes()
        if _is_async(route.endpoint) and not _awaits_something(route.endpoint)
    )
    assert not offenders, (
        "These handlers are `async def` but never await, so their sync work "
        f"blocks the event loop. Declare them with `def`: {offenders}"
    )


def test_app_dependencies_are_sync() -> None:
    offenders = set()
    for route in _api_routes():
        for call in _dependency_calls(route.dependant):
            func = call if inspect.isroutine(call) else type(call).__call__
            if _is_async(func) and func.__module__.startswith("app."):
                offenders.add(f"{func.__module__}.{func.__qualname__}")
    assert not offenders, (
        "Async dependencies run on the event loop; dependencies doing sync "
        f"work (database, JWT) must be `def`: {sorted(offenders)}"
    )


def test_slow_database_work_does_not_block_other_requests(monkeypatch) -> None:
    """Concurrent requests to a sync handler overlap their database time."""
    delay = 0.2
    requests = 4
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    event.listen(engine, "before_cursor_execute", lambda *_args: time.sleep(delay))
    monkeypatch.setattr(app.core.db, "engine", engine)

    async def fire() -> tuple[float, list[httpx.Response]]:
        transport = httpx.ASGITransport(app=application)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            started = time.perf_counter()
            responses = await asyncio.gather(
                *(client.get("/health-check") for _ in range(requests))
            )
            return time.perf_counter() - started, responses

    elapsed, responses = asyncio.run(fire())

    assert [r.status_code for r in responses] == [200] * requests
    # Served one at a time this takes requests * delay (0.8 s).
    assert elapsed < delay * 2.5, f"requests were serialized: {elapsed:.2f}s"
