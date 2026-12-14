import asyncio
import threading

import anyio
import anyio.to_thread
import pytest

from app.core.concurrency import run_async


async def _whoami(tag: str, *, suffix: str = "") -> tuple[str, int]:
    await asyncio.sleep(0)
    return tag + suffix, threading.get_ident()


def test_run_async_from_worker_thread_runs_on_the_event_loop() -> None:
    async def main() -> tuple[tuple[str, int], int]:
        result = await anyio.to_thread.run_sync(
            lambda: run_async(_whoami, "a", suffix="b")
        )
        return result, threading.get_ident()

    (value, ran_on), loop_thread = anyio.run(main)
    assert value == "ab"
    assert ran_on == loop_thread


def test_run_async_propagates_exceptions() -> None:
    async def boom() -> None:
        raise ValueError("nope")

    async def main() -> None:
        await anyio.to_thread.run_sync(lambda: run_async(boom))

    with pytest.raises(ValueError, match="nope"):
        anyio.run(main)


def test_run_async_without_loop_uses_a_fresh_one() -> None:
    assert run_async(_whoami, "x")[0] == "x"


def test_run_async_refuses_the_event_loop_thread() -> None:
    async def main() -> None:
        run_async(_whoami, "x")

    with pytest.raises(RuntimeError, match="await instead"):
        asyncio.run(main())
