"""Production-grade decorators. Sync + async. Thread-safe. Type-preserving."""

from __future__ import annotations

import asyncio
import functools
import logging
import random
import threading
import time
import warnings
import weakref
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any, Callable, Generic, Optional, ParamSpec, TypeVar

from ._utils import ensure_hashable, humanize_seconds, is_async_callable
from .exceptions import InvalidArgumentError, RateLimitError, RetryError

P = ParamSpec("P")
R = TypeVar("R")

logger = logging.getLogger("handy")


# ============================================================
# @timer
# ============================================================
def timer(func: Callable[P, R]) -> Callable[P, R]:
    """Measure execution time of sync or async callable."""
    if is_async_callable(func):
        @functools.wraps(func)
        async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            start = time.perf_counter()
            try:
                return await func(*args, **kwargs)  # type: ignore[misc]
            finally:
                logger.info(
                    "%s took %s",
                    func.__name__,
                    humanize_seconds(time.perf_counter() - start),
                )
        return async_wrapper  # type: ignore[return-value]

    @functools.wraps(func)
    def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        start = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            logger.info(
                "%s took %s",
                func.__name__,
                humanize_seconds(time.perf_counter() - start),
            )
    return sync_wrapper


# ============================================================
# @retry
# ============================================================
def retry(
    *,
    times: int = 3,
    delay: float = 0.0,
    backoff: float = 2.0,
    max_delay: float = 60.0,
    jitter: float = 0.0,
    exceptions: tuple[type[BaseException], ...] = (Exception,),
    on_retry: Optional[Callable[[int, BaseException], None]] = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Retry a sync or async callable on exception."""
    if times < 1:
        raise InvalidArgumentError("times must be >= 1")
    if delay < 0:
        raise InvalidArgumentError("delay must be >= 0")
    if not 0.0 <= jitter <= 1.0:
        raise InvalidArgumentError("jitter must be in [0, 1]")

    def _next_delay(current: float) -> float:
        d = min(current * backoff, max_delay)
        if jitter:
            d *= 1 - jitter + random.random() * jitter
        return d

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        if is_async_callable(func):
            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                current_delay = delay
                last_exc: Optional[BaseException] = None
                for attempt in range(1, times + 1):
                    try:
                        return await func(*args, **kwargs)  # type: ignore[misc]
                    except exceptions as exc:
                        last_exc = exc
                        logger.warning(
                            "%s attempt %d/%d failed: %s",
                            func.__name__, attempt, times, exc,
                        )
                        if attempt < times:
                            if on_retry:
                                on_retry(attempt, exc)
                            if current_delay > 0:
                                await asyncio.sleep(current_delay)
                            current_delay = _next_delay(current_delay)
                assert last_exc is not None
                raise RetryError(func.__name__, times, last_exc) from last_exc
            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            current_delay = delay
            last_exc: Optional[BaseException] = None
            for attempt in range(1, times + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as exc:
                    last_exc = exc
                    logger.warning(
                        "%s attempt %d/%d failed: %s",
                        func.__name__, attempt, times, exc,
                    )
                    if attempt < times:
                        if on_retry:
                            on_retry(attempt, exc)
                        if current_delay > 0:
                            time.sleep(current_delay)
                        current_delay = _next_delay(current_delay)
            assert last_exc is not None
            raise RetryError(func.__name__, times, last_exc) from last_exc
        return sync_wrapper
    return decorator


# ============================================================
# @cache — LRU + TTL + singleflight
# ============================================================
@dataclass
class CacheInfo:
    hits: int
    misses: int
    currsize: int
    maxsize: Optional[int]
    deduped: int = 0


class _LRUCache(Generic[R]):
    """Thread-safe LRU cache with optional TTL. Not public API."""

    def __init__(self, maxsize: Optional[int], ttl: Optional[float]) -> None:
        self._maxsize = maxsize
        self._ttl = ttl
        self._store: OrderedDict[Any, tuple[float, R]] = OrderedDict()
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0
        self._deduped = 0

    def get(self, key: Any) -> tuple[bool, R]:
        with self._lock:
            if key not in self._store:
                self._misses += 1
                return False, None  # type: ignore[return-value]
            ts, value = self._store[key]
            if self._ttl is not None and time.monotonic() - ts >= self._ttl:
                del self._store[key]
                self._misses += 1
                return False, None  # type: ignore[return-value]
            self._store.move_to_end(key)
            self._hits += 1
            return True, value

    def peek(self, key: Any) -> tuple[bool, R]:
        with self._lock:
            if key not in self._store:
                return False, None  # type: ignore[return-value]
            ts, value = self._store[key]
            if self._ttl is not None and time.monotonic() - ts >= self._ttl:
                del self._store[key]
                return False, None  # type: ignore[return-value]
            return True, value

    def incr_deduped(self) -> None:
        with self._lock:
            self._deduped += 1

    def put(self, key: Any, value: R) -> None:
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)
            self._store[key] = (time.monotonic(), value)
            if self._maxsize is not None and len(self._store) > self._maxsize:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._hits = 0
            self._misses = 0
            self._deduped = 0

    def info(self) -> CacheInfo:
        with self._lock:
            return CacheInfo(
                hits=self._hits,
                misses=self._misses,
                currsize=len(self._store),
                maxsize=self._maxsize,
                deduped=self._deduped,
            )


# --- singleflight machinery ---
_thread_computing = threading.local()


def _get_thread_computing() -> set:
    if not hasattr(_thread_computing, "keys"):
        _thread_computing.keys = set()
    return _thread_computing.keys


_async_computing: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def _get_task_computing() -> set:
    task = asyncio.current_task()
    if task is None:
        return set()
    if task not in _async_computing:
        _async_computing[task] = set()
    return _async_computing[task]


class _InFlight:
    __slots__ = ("event", "ok", "value")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.ok = False
        self.value: Any = None

    def complete(self, value: Any) -> None:
        self.ok = True
        self.value = value
        self.event.set()

    def fail(self, exc: BaseException) -> None:
        self.ok = False
        self.value = exc
        self.event.set()

    def wait(self) -> Any:
        self.event.wait()
        if self.ok:
            return self.value
        raise self.value


class _AsyncInFlight:
    __slots__ = ("event", "ok", "value")

    def __init__(self) -> None:
        self.event = asyncio.Event()
        self.ok = False
        self.value: Any = None

    def complete(self, value: Any) -> None:
        self.ok = True
        self.value = value
        self.event.set()

    def fail(self, exc: BaseException) -> None:
        self.ok = False
        self.value = exc
        self.event.set()

    async def wait(self) -> Any:
        await self.event.wait()
        if self.ok:
            return self.value
        raise self.value


class _Singleflight:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight: dict[Any, _InFlight] = {}

    def acquire(self, key: Any) -> tuple[bool, _InFlight]:
        with self._lock:
            existing = self._inflight.get(key)
            if existing is not None:
                return False, existing
            new = _InFlight()
            self._inflight[key] = new
            return True, new

    def release(self, key: Any) -> None:
        with self._lock:
            self._inflight.pop(key, None)


class _AsyncSingleflight:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inflight: dict[Any, _AsyncInFlight] = {}

    def acquire(self, key: Any) -> tuple[bool, _AsyncInFlight]:
        with self._lock:
            existing = self._inflight.get(key)
            if existing is not None:
                return False, existing
            new = _AsyncInFlight()
            self._inflight[key] = new
            return True, new

    def release(self, key: Any) -> None:
        with self._lock:
            self._inflight.pop(key, None)


def cache(
    *,
    ttl: Optional[float] = None,
    maxsize: Optional[int] = 128,
    key: Optional[Callable[..., Any]] = None,
    singleflight: bool = True,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """
    Thread-safe LRU cache with optional TTL and singleflight deduplication.

    :param ttl: time-to-live in seconds (None = forever).
    :param maxsize: max entries; oldest evicted (LRU). None = unlimited.
    :param key: custom key function; default uses args + sorted kwargs.
    :param singleflight: if True (default), concurrent misses for the same key
        dedupe: one computes, others wait and get the same result or exception.
        Set False for legacy behavior (every concurrent miss computes).
    """
    if ttl is not None and ttl <= 0:
        raise InvalidArgumentError("ttl must be > 0 or None")
    if maxsize is not None and maxsize < 1:
        raise InvalidArgumentError("maxsize must be >= 1 or None")

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        store: _LRUCache[R] = _LRUCache(maxsize=maxsize, ttl=ttl)

        def _make_key(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
            if key is not None:
                return key(*args, **kwargs)
            k = args + tuple(sorted(kwargs.items()))
            ensure_hashable(k)
            return k

        if is_async_callable(func):
            sf: Optional[_AsyncSingleflight] = _AsyncSingleflight() if singleflight else None

            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                k = _make_key(args, kwargs)

                hit, value = store.get(k)
                if hit:
                    return value

                if sf is None:
                    result = await func(*args, **kwargs)  # type: ignore[misc]
                    store.put(k, result)
                    return result

                task_computing = _get_task_computing()
                if k in task_computing:
                    return await func(*args, **kwargs)  # type: ignore[misc]

                is_computer, inflight = sf.acquire(k)
                if not is_computer:
                    store.incr_deduped()
                    return await inflight.wait()

                try:
                    hit, value = store.peek(k)
                    if hit:
                        store.incr_deduped()
                        inflight.complete(value)
                        return value

                    task_computing.add(k)
                    try:
                        result = await func(*args, **kwargs)  # type: ignore[misc]
                        store.put(k, result)
                        inflight.complete(result)
                        return result
                    except BaseException as exc:
                        inflight.fail(exc)
                        raise
                    finally:
                        task_computing.discard(k)
                finally:
                    sf.release(k)

            wrapper: Any = async_wrapper
        else:
            sf_sync: Optional[_Singleflight] = _Singleflight() if singleflight else None

            @functools.wraps(func)
            def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                k = _make_key(args, kwargs)

                hit, value = store.get(k)
                if hit:
                    return value

                if sf_sync is None:
                    result = func(*args, **kwargs)
                    store.put(k, result)
                    return result

                computing = _get_thread_computing()
                if k in computing:
                    return func(*args, **kwargs)

                is_computer, inflight = sf_sync.acquire(k)
                if not is_computer:
                    store.incr_deduped()
                    return inflight.wait()

                try:
                    hit, value = store.peek(k)
                    if hit:
                        store.incr_deduped()
                        inflight.complete(value)
                        return value

                    computing.add(k)
                    try:
                        result = func(*args, **kwargs)
                        store.put(k, result)
                        inflight.complete(result)
                        return result
                    except BaseException as exc:
                        inflight.fail(exc)
                        raise
                    finally:
                        computing.discard(k)
                finally:
                    sf_sync.release(k)

            wrapper = sync_wrapper

        wrapper.cache_clear = store.clear
        wrapper.cache_info = store.info
        return wrapper

    return decorator


# ============================================================
# @rate_limit — token bucket
# ============================================================
def rate_limit(
    *,
    calls: int,
    period: float = 1.0,
    burst: Optional[int] = None,
    blocking: bool = True,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Token-bucket rate limiter. Sync + async."""
    if calls < 1:
        raise InvalidArgumentError("calls must be >= 1")
    if period <= 0:
        raise InvalidArgumentError("period must be > 0")
    capacity = burst if burst is not None else calls
    if capacity < 1:
        raise InvalidArgumentError("burst must be >= 1")
    rate = calls / period

    class _Bucket:
        def __init__(self) -> None:
            self.tokens: float = float(capacity)
            self.last: float = time.monotonic()
            self.lock = threading.Lock()

        def _refill(self) -> None:
            now = time.monotonic()
            elapsed = now - self.last
            self.tokens = min(capacity, self.tokens + elapsed * rate)
            self.last = now

        def try_acquire(self) -> tuple[bool, float]:
            with self.lock:
                self._refill()
                if self.tokens >= 1:
                    self.tokens -= 1
                    return True, 0.0
                return False, (1 - self.tokens) / rate

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        bucket = _Bucket()

        if is_async_callable(func):
            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                while True:
                    ok, wait = bucket.try_acquire()
                    if ok:
                        break
                    if not blocking:
                        raise RateLimitError(func.__name__, wait)
                    await asyncio.sleep(wait)
                return await func(*args, **kwargs)  # type: ignore[misc]
            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            while True:
                ok, wait = bucket.try_acquire()
                if ok:
                    break
                if not blocking:
                    raise RateLimitError(func.__name__, wait)
                time.sleep(wait)
            return func(*args, **kwargs)
        return sync_wrapper

    return decorator


# ============================================================
# @log_calls
# ============================================================
def log_calls(
    *,
    level: int = logging.DEBUG,
    max_arg_len: int = 1000,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Log entry/exit of sync or async callable; truncate long reprs."""

    def _trim(value: Any) -> str:
        s = repr(value)
        return s if len(s) <= max_arg_len else s[:max_arg_len] + "…"

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        if is_async_callable(func):
            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                logger.log(level, "→ %s(args=%s, kwargs=%s)",
                           func.__name__, _trim(args), _trim(kwargs))
                try:
                    result = await func(*args, **kwargs)  # type: ignore[misc]
                except Exception as exc:
                    logger.log(level, "✗ %s raised %s: %s",
                               func.__name__, type(exc).__name__, exc)
                    raise
                logger.log(level, "← %s returned %s", func.__name__, _trim(result))
                return result
            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            logger.log(level, "→ %s(args=%s, kwargs=%s)",
                       func.__name__, _trim(args), _trim(kwargs))
            try:
                result = func(*args, **kwargs)
            except Exception as exc:
                logger.log(level, "✗ %s raised %s: %s",
                           func.__name__, type(exc).__name__, exc)
                raise
            logger.log(level, "← %s returned %s", func.__name__, _trim(result))
            return result
        return sync_wrapper

    return decorator


# ============================================================
# @timeout
# ============================================================
def timeout(
    *,
    seconds: float,
    use_thread: bool = True,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Enforce a time budget on a sync or async callable."""
    if seconds <= 0:
        raise InvalidArgumentError("seconds must be > 0")

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        if is_async_callable(func):
            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                try:
                    return await asyncio.wait_for(
                        func(*args, **kwargs),  # type: ignore[misc]
                        timeout=seconds,
                    )
                except asyncio.TimeoutError as exc:
                    from .exceptions import TimeoutError_ as _TO
                    raise _TO(func.__name__, seconds) from exc
            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            from .exceptions import TimeoutError_ as _TO
            if not use_thread:
                start = time.perf_counter()
                result = func(*args, **kwargs)
                if time.perf_counter() - start > seconds:
                    raise _TO(func.__name__, seconds)
                return result

            result_box: dict[str, Any] = {}
            exc_box: dict[str, BaseException] = {}

            def target() -> None:
                try:
                    result_box["value"] = func(*args, **kwargs)
                except BaseException as exc:  # noqa: BLE001
                    exc_box["exc"] = exc

            t = threading.Thread(target=target, daemon=True)
            t.start()
            t.join(timeout=seconds)
            if t.is_alive():
                raise _TO(func.__name__, seconds)
            if "exc" in exc_box:
                raise exc_box["exc"]
            return result_box["value"]

        return sync_wrapper

    return decorator


# ============================================================
# @deprecated
# ============================================================
def deprecated(
    *,
    reason: Optional[str] = None,
    since: Optional[str] = None,
    removed_in: Optional[str] = None,
    stacklevel: int = 2,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Mark a callable as deprecated. Emits DeprecationWarning on each call."""

    def _build_message(func_name: str) -> str:
        parts = [f"{func_name} is deprecated"]
        if since:
            parts.append(f"since {since}")
        if removed_in:
            parts.append(f"and will be removed in {removed_in}")
        if reason:
            parts.append(f"({reason})")
        return " ".join(parts)

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        msg = _build_message(func.__name__)

        if is_async_callable(func):
            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                warnings.warn(msg, DeprecationWarning, stacklevel=stacklevel)
                return await func(*args, **kwargs)  # type: ignore[misc]
            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            warnings.warn(msg, DeprecationWarning, stacklevel=stacklevel)
            return func(*args, **kwargs)
        return sync_wrapper

    return decorator


# ============================================================
# @memoize_on_disk — sqlite3, zero deps, TTL + LRU
# ============================================================
class _DiskCache:
    """SQLite-backed cache. Safe for concurrent processes (WAL mode)."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS cache (
        key BLOB PRIMARY KEY,
        value BLOB NOT NULL,
        created_at REAL NOT NULL,
        accessed_at REAL NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_accessed ON cache(accessed_at);
    """

    def __init__(self, path: str, ttl: Optional[float], maxsize: Optional[int]) -> None:
        import sqlite3

        self._ttl = ttl
        self._maxsize = maxsize
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            path,
            timeout=30.0,
            isolation_level=None,
            check_same_thread=False,
        )
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(self._SCHEMA)

    def get(self, key: bytes) -> tuple[bool, Any]:
        import pickle

        with self._lock:
            row = self._conn.execute(
                "SELECT value, created_at FROM cache WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                return False, None
            value_blob, created_at = row
            if self._ttl is not None and time.time() - created_at >= self._ttl:
                self._conn.execute("DELETE FROM cache WHERE key = ?", (key,))
                return False, None
            self._conn.execute(
                "UPDATE cache SET accessed_at = ? WHERE key = ?",
                (time.time(), key),
            )
            return True, pickle.loads(value_blob)

    def put(self, key: bytes, value: Any) -> None:
        import pickle

        blob = pickle.dumps(value, protocol=pickle.HIGHEST_PROTOCOL)
        now = time.time()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO cache (key, value, created_at, accessed_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value=excluded.value,
                    created_at=excluded.created_at,
                    accessed_at=excluded.accessed_at
                """,
                (key, blob, now, now),
            )
            if self._maxsize is not None:
                count = self._conn.execute(
                    "SELECT COUNT(*) FROM cache"
                ).fetchone()[0]
                if count > self._maxsize:
                    to_delete = count - self._maxsize
                    self._conn.execute(
                        """
                        DELETE FROM cache WHERE key IN (
                            SELECT key FROM cache
                            ORDER BY accessed_at ASC
                            LIMIT ?
                        )
                        """,
                        (to_delete,),
                    )

    def clear(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM cache")

    def size(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM cache").fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def memoize_on_disk(
    *,
    path: str = "handy_cache.sqlite",
    ttl: Optional[float] = None,
    maxsize: Optional[int] = None,
    key: Optional[Callable[..., Any]] = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Persistent memoization backed by SQLite (zero deps)."""
    import hashlib
    import pickle

    if ttl is not None and ttl <= 0:
        raise InvalidArgumentError("ttl must be > 0 or None")
    if maxsize is not None and maxsize < 1:
        raise InvalidArgumentError("maxsize must be >= 1 or None")

    def decorator(func: Callable[P, R]) -> Callable[P, R]:
        store = _DiskCache(path=path, ttl=ttl, maxsize=maxsize)

        def _to_key(args: tuple[Any, ...], kwargs: dict[str, Any]) -> bytes:
            if key is not None:
                raw = key(*args, **kwargs)
            else:
                raw = (args, tuple(sorted(kwargs.items())))
            try:
                return hashlib.sha256(pickle.dumps(raw, protocol=5)).digest()
            except (pickle.PicklingError, TypeError) as exc:
                from .exceptions import CacheKeyError
                raise CacheKeyError(
                    f"Cannot build disk cache key for {func.__name__}: {exc}"
                ) from exc

        if is_async_callable(func):
            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                k = _to_key(args, kwargs)
                hit, value = store.get(k)
                if hit:
                    return value
                result = await func(*args, **kwargs)  # type: ignore[misc]
                store.put(k, result)
                return result

            wrapper: Any = async_wrapper
        else:
            @functools.wraps(func)
            def sync_wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
                k = _to_key(args, kwargs)
                hit, value = store.get(k)
                if hit:
                    return value
                result = func(*args, **kwargs)
                store.put(k, result)
                return result
            wrapper = sync_wrapper

        wrapper.cache_clear = store.clear
        wrapper.cache_size = store.size
        wrapper.cache_close = store.close
        return wrapper

    return decorator


__all__ = [
    "timer", "retry", "cache", "rate_limit", "log_calls",
    "timeout", "deprecated", "memoize_on_disk",
]