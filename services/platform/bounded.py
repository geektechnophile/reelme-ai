"""Bounded in-memory primitives so long-lived services cannot grow the heap without limit.

Every long-running service in this repo keeps per-client state in memory (rate-limit
windows, replay nonces, WebRTC sessions, black-box ledger rows, DLQ entries). Each of
those structures previously used a plain ``dict``/``list``/``deque`` and therefore grew
linearly with traffic. These primitives add an explicit cap and an eviction policy so
memory usage is a function of configuration, not of uptime.

Thread-safety: all containers guard their mutation with a ``threading.Lock`` because
FastAPI runs sync dependencies and the render worker in thread pools.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Iterable, Iterator
from typing import Generic, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class TtlMap(Generic[K, V]):
    """Insertion-ordered map with a hard ``max_entries`` cap and per-entry TTL.

    Eviction order is least-recently-used first, then expired entries. A single key can
    never cause unbounded growth and the total cardinality is provably ``<= max_entries``.
    """

    __slots__ = ("_clock", "_data", "_last_purge", "_lock", "_max_entries", "_ttl_s")

    def __init__(
        self,
        *,
        max_entries: int,
        ttl_s: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        if ttl_s is not None and ttl_s <= 0:
            raise ValueError("ttl_s must be positive when provided")
        self._max_entries = max_entries
        self._ttl_s = ttl_s
        self._clock = clock
        self._data: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._last_purge = 0.0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            self._purge_expired_locked()
            return len(self._data)

    def __contains__(self, key: object) -> bool:
        return self.get(key) is not None  # type: ignore[arg-type]

    def get(self, key: K) -> V | None:
        with self._lock:
            entry = self._data.get(key)
            if entry is None:
                return None
            stored_at, value = entry
            if self._is_expired(stored_at):
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return value

    def set(self, key: K, value: V) -> None:
        with self._lock:
            self._data[key] = (self._clock(), value)
            self._data.move_to_end(key)
            self._purge_expired_locked()
            while len(self._data) > self._max_entries:
                self._data.popitem(last=False)

    def pop(self, key: K) -> V | None:
        with self._lock:
            entry = self._data.pop(key, None)
            return None if entry is None else entry[1]

    def items(self) -> Iterator[tuple[K, V]]:
        with self._lock:
            self._purge_expired_locked()
            snapshot = [(k, v) for k, (_, v) in self._data.items()]
        return iter(snapshot)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def _is_expired(self, stored_at: float) -> bool:
        return self._ttl_s is not None and (self._clock() - stored_at) > self._ttl_s

    def _purge_expired_locked(self) -> None:
        """Drop expired entries, amortised to at most one full scan per half-TTL."""
        if self._ttl_s is None:
            return
        now = self._clock()
        if now - self._last_purge < min(self._ttl_s / 2.0, 1.0):
            return
        self._last_purge = now
        stale = [key for key, (stored_at, _) in self._data.items() if self._is_expired(stored_at)]
        for key in stale:
            del self._data[key]


class BoundedSet(Generic[K]):
    """Set with FIFO eviction at ``max_entries`` (replay-nonce / billing-key dedupe)."""

    __slots__ = ("_lock", "_order", "_seen")

    def __init__(self, *, max_entries: int) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        self._order: deque[K] = deque(maxlen=max_entries)
        self._seen: set[K] = set()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._seen)

    def __contains__(self, item: object) -> bool:
        with self._lock:
            return item in self._seen

    def add(self, item: K) -> bool:
        """Return ``True`` when the item was newly added, ``False`` when already present."""
        with self._lock:
            if item in self._seen:
                return False
            if len(self._order) == self._order.maxlen:
                self._seen.discard(self._order[0])
            self._order.append(item)
            self._seen.add(item)
            return True


class BoundedList(Generic[V]):
    """Thread-safe append-only ring buffer keeping the newest ``max_entries`` items."""

    __slots__ = ("_items", "_lock", "_max_entries", "_total_appended")

    def __init__(self, *, max_entries: int) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        self._max_entries = max_entries
        self._items: deque[V] = deque(maxlen=max_entries)
        self._total_appended = 0
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def append(self, item: V) -> int:
        """Append and return the monotonic 1-based sequence number of the item."""
        with self._lock:
            self._total_appended += 1
            self._items.append(item)
            return self._total_appended

    def snapshot(self) -> list[V]:
        with self._lock:
            return list(self._items)

    def extend(self, items: Iterable[V]) -> None:
        for item in items:
            self.append(item)

    @property
    def total_appended(self) -> int:
        with self._lock:
            return self._total_appended

    @property
    def max_entries(self) -> int:
        return self._max_entries


class BoundedDict(Generic[K, V]):
    """LRU-capped mutable mapping with a dict-like read surface.

    Behaviour for an evicted key is the documented trade-off of every bounded cache: the
    caller sees a miss and recomputes. Writes stay O(1) amortised.
    """

    __slots__ = ("_data", "_lock", "_max_entries")

    def __init__(self, *, max_entries: int) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")
        self._max_entries = max_entries
        self._data: OrderedDict[K, V] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._data)

    def __contains__(self, key: object) -> bool:
        with self._lock:
            return key in self._data

    def __getitem__(self, key: K) -> V:
        with self._lock:
            value = self._data[key]
            self._data.move_to_end(key)
            return value

    def __setitem__(self, key: K, value: V) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self._max_entries:
                self._data.popitem(last=False)

    def get(self, key: K, default: V | None = None) -> V | None:
        with self._lock:
            if key not in self._data:
                return default
            value = self._data[key]
            self._data.move_to_end(key)
            return value

    def setdefault(self, key: K, default: V) -> V:
        with self._lock:
            existing = self._data.get(key)
            if existing is not None:
                return existing
            self[key] = default
            return default

    def pop(self, key: K, default: V | None = None) -> V | None:
        with self._lock:
            return self._data.pop(key, default)

    def values(self) -> list[V]:
        with self._lock:
            return list(self._data.values())

    def keys(self) -> list[K]:
        with self._lock:
            return list(self._data.keys())

    def items(self) -> list[tuple[K, V]]:
        with self._lock:
            return list(self._data.items())

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    @property
    def max_entries(self) -> int:
        return self._max_entries
