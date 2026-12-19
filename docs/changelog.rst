Changelog
=========

All notable changes to ``handy-decorators-zmey`` follow `Keep a Changelog`_ format.

.. _Keep a Changelog: https://keepachangelog.com/en/1.1.0/

0.3.0 (2026-12-19)
------------------

**Added**

- Singleflight deduplication in ``@cache`` (default on).
  Concurrent misses for the same key share one computation.
- ``CacheInfo.deduped`` field — count of deduplicated calls.
- ``@cache(singleflight=False)`` opt-out for legacy behavior.
- Reentrancy protection for both sync (thread-local) and async (task-local)
  — recursive same-key calls bypass singleflight without deadlock.

**Changed**

- ``@retry`` ``on_retry`` hook is now called only when another attempt
  is coming — no longer fires on the final exhausted attempt.

**Fixed**

- ``@retry`` with ``on_retry`` no longer reports the last attempt when
  exhaustion occurs.

0.2.0 (2026-12-15)
------------------

**Added**

- ``@timeout(seconds, use_thread)`` — hard cancel for async, best-effort
  for sync.
- ``@deprecated(since, removed_in, reason)`` — ``DeprecationWarning`` with
  proper ``stacklevel``.
- ``@memoize_on_disk(path, ttl, maxsize)`` — SQLite-backed persistent cache.
- Async support across all decorators.
- ``HandyTimeoutError`` — subclass of builtin ``TimeoutError``.
- Type annotations preserved via ``ParamSpec`` (requires Python 3.10+).
- ``py.typed`` marker (PEP 561).

0.1.0 (2026-12-01)
------------------

**Added**

- Initial release.
- ``@timer`` — measure execution time.
- ``@retry`` — retry with backoff, jitter, exceptions filter.
- ``@cache`` — thread-safe LRU with TTL.
- ``@rate_limit`` — token-bucket limiter.
- ``@log_calls`` — structured call logging.
- Custom exceptions: ``HandyError``, ``RetryError``, ``RateLimitError``,
  ``CacheKeyError``, ``InvalidArgumentError``.