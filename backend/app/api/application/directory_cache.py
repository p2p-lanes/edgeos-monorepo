"""Short-lived in-process cache for portal attendees-directory pages.

A directory page depends only on the popup, the query parameters and each
listed attendee's own sharing preferences, never on who is asking. Once a
caller has passed the per-request access checks, a page computed for another
caller of the same tenant can be reused.

Entries expire after ``DIRECTORY_CACHE_TTL_SECONDS``. Privacy writes drop the
popup's entries in this process immediately; other worker processes converge
within the TTL.
"""

import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable, Hashable
from typing import Any, TypeVar

T = TypeVar("T")

DEFAULT_MAX_ENTRIES = 256


class DirectoryCache:
    def __init__(
        self,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_entries = max_entries
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[Any, ...], tuple[float, Any]] = OrderedDict()
        # Bumped on invalidation so a page computed before a privacy write is
        # never stored after it.
        self._generations: dict[uuid.UUID, int] = {}

    def get_or_compute(
        self,
        tenant_id: uuid.UUID,
        popup_id: uuid.UUID,
        params: tuple[Hashable, ...],
        ttl_seconds: int,
        compute: Callable[[], T],
    ) -> T:
        if ttl_seconds <= 0:
            return compute()

        key = (tenant_id, popup_id, *params)
        with self._lock:
            cached = self._entries.get(key)
            if cached is not None and cached[0] > self._clock():
                self._entries.move_to_end(key)
                return cached[1]
            generation = self._generations.get(popup_id, 0)

        value = compute()

        with self._lock:
            if self._generations.get(popup_id, 0) == generation:
                self._entries[key] = (self._clock() + ttl_seconds, value)
                self._entries.move_to_end(key)
                while len(self._entries) > self._max_entries:
                    self._entries.popitem(last=False)
        return value

    def invalidate_popup(self, popup_id: uuid.UUID) -> None:
        with self._lock:
            self._generations[popup_id] = self._generations.get(popup_id, 0) + 1
            for key in [key for key in self._entries if key[1] == popup_id]:
                del self._entries[key]

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._generations.clear()


directory_cache = DirectoryCache()
