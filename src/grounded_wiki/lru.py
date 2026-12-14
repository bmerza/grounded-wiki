"""Small bounded LRU caches with entry and byte limits."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable


class LruCache[T]:
    """Bounded LRU cache with hit/miss counters.

    Bounded by both entry count and total bytes: article-sized values range from
    a few KB to nearly 1 MB, so an entry cap alone could occupy tens of
    megabytes. A single value larger than the byte budget is not cached at all.

    ``size_of`` must return a stable byte size for a value; it defaults to
    ``len`` for bytes and strings, and callers pass an explicit sizer otherwise.
    """

    def __init__(
        self,
        max_entries: int,
        max_bytes: int,
        *,
        size_of: Callable[[T], int] | None = None,
    ) -> None:
        if max_entries < 0:
            raise ValueError("max_entries must be >= 0")
        if max_bytes < 0:
            raise ValueError("max_bytes must be >= 0")
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._size_of = size_of or _default_size
        self._data: OrderedDict[str, T] = OrderedDict()
        self._bytes = 0
        self.hits = 0
        self.misses = 0

    @property
    def bytes(self) -> int:
        return self._bytes

    @property
    def size_bytes(self) -> int:
        return self._bytes

    def __len__(self) -> int:
        return len(self._data)

    def get(self, key: str) -> T | None:
        value = self._data.get(key)
        if value is None:
            self.misses += 1
            return None
        self._data.move_to_end(key)
        self.hits += 1
        return value

    def put(self, key: str, value: T) -> None:
        if self._max_entries == 0 or self._max_bytes == 0:
            return
        size = self._size_of(value)
        if size > self._max_bytes:
            # Caching it would evict everything else and still not fit.
            return
        previous = self._data.pop(key, None)
        if previous is not None:
            self._bytes -= self._size_of(previous)
        self._data[key] = value
        self._bytes += size
        while len(self._data) > self._max_entries or self._bytes > self._max_bytes:
            _, evicted = self._data.popitem(last=False)
            self._bytes -= self._size_of(evicted)

    def clear(self) -> None:
        self._data.clear()
        self._bytes = 0
        self.hits = 0
        self.misses = 0


def _default_size(value: object) -> int:
    try:
        return len(value)  # type: ignore[arg-type]
    except TypeError:
        return 0
