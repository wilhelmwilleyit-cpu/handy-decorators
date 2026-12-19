User guide
==========

This guide walks through every decorator in ``handy-decorators-zmey``: what it
does, when to use it, and how to configure it. For full signatures, see
:doc:`api`.

.. _guide-timer:

@timer
------

**Measure execution time and log it.** Writes to the ``handy`` logger at
``INFO`` level.

.. code-block:: python

   import logging
   from handy import timer

   logging.basicConfig(level=logging.INFO)

   @timer
   def add(a: int, b: int) -> int:
       return a + b

   add(2, 3)
   # INFO handy: add took 234.5µs

**Works with async:**

.. code-block:: python

   @timer
   async def fetch():
       await asyncio.sleep(0.1)

   await fetch()
   # INFO handy: fetch took 100.2ms

**Why use it?**

- Understand hot paths in a CLI tool without installing ``py-spy``.
- Measure external calls (HTTP, DB) in production logs.
- Zero overhead when the logger level is above ``INFO`` — formatting is lazy.

**Options:** no arguments. Just wrap.

.. tip::

   For per-call metrics (Prometheus, StatsD), pass a callback via your own
   wrapper. ``@timer`` is intentionally simple — use ``contextlib`` patterns
   when you need structured telemetry.

.. _guide-retry:

@retry
------

**Retry on exception** with exponential backoff, optional jitter, and a hook.

.. code-block:: python

   from handy import retry

   @retry(times=5, delay=1, backoff=2, max_delay=30, jitter=0.1)
   def fetch_data(url: str) -> bytes:
       return requests.get(url).content

**How it behaves:**

- Attempts up to ``times`` total (default 3).
- Between failures, sleeps ``delay`` × ``backoff^n`` (capped by ``max_delay``).
- ``jitter`` adds randomness — prevents thundering herd.
- Catches only exceptions listed in ``exceptions`` (default: all).
- On exhaustion raises :class:`~handy.exceptions.RetryError`.

**Jitter — why it matters.** If 100 clients retry the same API at the
same time, without jitter they all hit it at 1s, 2s, 4s... with jitter,
they spread out. Set ``jitter=0.5`` to randomly shave up to 50% off
each delay.

**The ``on_retry`` hook** — called *before each retry*, not after the
final failed attempt:

.. code-block:: python

   def log_attempt(attempt_num: int, exc: BaseException) -> None:
       log.info("attempt %d failed: %s", attempt_num, exc)

   @retry(times=3, on_retry=log_attempt)
   def flaky():
       ...

**Async support** — uses ``await asyncio.sleep()`` instead of ``time.sleep()``.
The structure is identical.

.. _guide-cache:

@cache
------

**Thread-safe LRU cache with optional TTL and singleflight.**

.. code-block:: python

   from handy import cache

   @cache(ttl=60, maxsize=128)
   def expensive(n: int) -> int:
       return n * n

   expensive(5)     # computes
   expensive(5)     # hits cache
   expensive.cache_info()
   # CacheInfo(hits=1, misses=1, currsize=1, maxsize=128, deduped=0)

**Parameters:**

- ``ttl`` — seconds to live. ``None`` = forever.
- ``maxsize`` — max entries (LRU eviction). ``None`` = unlimited.
- ``key`` — custom key function. Default: ``args + sorted(kwargs)``.
- ``singleflight`` — deduplicate concurrent misses (default ``True``).

**Singleflight — the killer feature.** Twenty threads hit the same key at
the same instant. Without singleflight, all 20 compute. With it, **one**
computes and 19 wait for its result (or its exception).

.. code-block:: python

   calls = []

   @cache()
   def slow(x):
       calls.append(x)
       time.sleep(0.05)
       return x * 2

   threads = [Thread(target=slow, args=(1,)) for _ in range(20)]
   for t in threads: t.start()
   for t in threads: t.join()

   len(calls)                    # 1, not 20
   slow.cache_info().deduped     # 19

**Why singleflight matters in practice.** API calls, database queries,
ML inference — all expensive, all benefit. This is the difference between
"20 requests to Stripe" and "1 request to Stripe".

**The ``CacheInfo`` fields:**

- ``hits`` — cache hits
- ``misses`` — cache misses
- ``currsize`` — current entries
- ``maxsize`` — configured max size
- ``deduped`` — times a caller was deduplicated by singleflight

Real computations = ``misses - deduped``.

**Reentrancy.** If your function calls itself with the same key, singleflight
detects it (via thread-local / task-local tracking) and bypasses — **no
deadlock**. Tested.

**Exception handling.** If the computing call raises, all waiters receive
the same exception. To retry, apply ``@retry`` **outside** ``@cache``:

.. code-block:: python

   @retry(times=3)          # ← outside
   @cache()
   def fetch(url):
       ...

Now a failed fetch is retried; waiters wait for the retry chain to settle.

**Async support.** Works with ``async def``. Uses ``asyncio.Event`` and
``WeakKeyDictionary[Task]`` for reentrancy tracking — see the architecture
comment in ``decorators.py``.

.. _guide-disk:

@memoize_on_disk
----------------

**Persistent memoization backed by SQLite.** Zero dependencies, multi-process
safe (WAL mode).

.. code-block:: python

   from handy import memoize_on_disk

   @memoize_on_disk(path="cache.sqlite", ttl=3600, maxsize=10_000)
   def expensive_hash(data: bytes) -> str:
       return hashlib.sha256(data).hexdigest()

**When to use:**

- Results you want to survive process restarts.
- Expensive computations shared across multiple workers.
- Parsed data from slow file I/O.

**When NOT to use:**

- Very large objects (SQLite row size limits).
- Hot path with strict latency needs — disk I/O is slower than memory.
- Data with secrets — SQLite file stores pickled bytes in plain text.

**Requirements:**

- Arguments and return value must be **picklable**.
- Unpicklable key → ``CacheKeyError`` with a clear message.
- Unpicklable value → ``pickle.PicklingError`` propagates.

**Helper methods:**

.. code-block:: python

   f.cache_size()    # number of entries
   f.cache_clear()   # wipe all
   f.cache_close()   # close the SQLite connection

Call ``cache_close()`` when you're done with the decorated function (at
process shutdown, or in tests).

.. warning::

   ``@memoize_on_disk`` does **not** implement singleflight. If 20 processes
   miss the same key simultaneously, all 20 compute. SQLite writes are atomic
   (upsert), so no corruption — but wasted work. For deduplication, use
   ``@cache`` (in-memory) or add an external lock.

.. _guide-rate:

@rate_limit
-----------

**Token-bucket rate limiter** with burst and non-blocking modes.

.. code-block:: python

   from handy import rate_limit

   @rate_limit(calls=10, period=1.0, burst=20)
   def call_api(endpoint: str) -> dict:
       return requests.get(endpoint).json()

**Parameters:**

- ``calls`` — refill rate (tokens per ``period`` seconds).
- ``period`` — window in seconds.
- ``burst`` — max burst capacity (defaults to ``calls``).
- ``blocking`` — ``True`` (default): sleep until token available.
  ``False``: raise :class:`~handy.exceptions.RateLimitError`.

**Token bucket vs sliding window.** Most naive rate limiters use sliding
windows: "no more than N calls in the last T seconds". Our token bucket:

- Starts with ``burst`` tokens (you can spike immediately)
- Refills at ``calls / period`` per second
- Each call consumes 1 token

Example: ``calls=2, period=0.2`` → burst 2, refill 10 tokens/s.
- Calls 1 and 2: instant (burst).
- Call 3: waits ~0.1s (one token worth).

A sliding window would make call 3 wait the full 0.2s — worse for bursty
workloads. Token bucket is smoother.

**Non-blocking mode** — good for API handlers:

.. code-block:: python

   @rate_limit(calls=5, period=1.0, blocking=False)
   def fast_call():
       ...

   try:
       fast_call()
   except RateLimitError as e:
       return {"error": "rate limited", "retry_after": e.retry_after}

**Async support** — uses ``asyncio.sleep()``.

.. _guide-timeout:

@timeout
--------

**Enforce a time budget** on sync or async callables.

.. code-block:: python

   from handy import timeout

   @timeout(seconds=5)
   def slow_operation() -> int:
       time.sleep(10)
       return 42

   try:
       slow_operation()
   except HandyTimeoutError as e:
       print(f"{e.func_name} timed out after {e.seconds}s")

**Async — real cancellation.** Uses ``asyncio.wait_for``. The coroutine
is **actually cancelled**; its ``finally`` blocks run.

**Sync — best effort.** Python cannot force-kill a thread. ``@timeout``
on sync functions:

1. Runs the function in a worker thread.
2. Waits ``t.join(timeout=seconds)``.
3. If still alive — raises ``HandyTimeoutError`` in the caller thread.
4. **Worker keeps running** in the background until it finishes.

Use sync ``@timeout`` as a safety net, **not** for CPU-bound loops that
must stop. For strict sync timeout, use ``use_thread=False``:

.. code-block:: python

   @timeout(seconds=5, use_thread=False)
   def still_runs_full_time():
       ...

This variant **runs the function to completion**, then checks the clock
and raises if it overran. No threading overhead, but no real timeout either.

**``HandyTimeoutError`` is a subclass of builtin ``TimeoutError``** —
you can catch ``except TimeoutError:`` and still get our exception.

.. _guide-log:

@log_calls
----------

**Structured entry/exit/exception logging.**

.. code-block:: python

   import logging
   from handy import log_calls

   @log_calls(level=logging.INFO)
   def add(a: int, b: int) -> int:
       return a + b

   add(1, 2)
   # INFO handy: → add(args=(1, 2), kwargs={})
   # INFO handy: ← add returned 3

**Parameters:**

- ``level`` — log level (default ``DEBUG``).
- ``max_arg_len`` — truncate ``repr()`` to this many chars (default 1000).

**Why truncation?** A DataFrame with 100k rows has a ``repr()`` of megabytes.
One log call can flood your logs. ``max_arg_len=1000`` adds ``…`` at the end.

**Exceptions are logged but re-raised unchanged** — the caller's exception
handling still works.

**Async support** — works with ``async def``.

.. _guide-deprecated:

@deprecated
-----------

**Emit ``DeprecationWarning`` on every call** with proper ``stacklevel``.

.. code-block:: python

   from handy import deprecated

   @deprecated(since="0.2", removed_in="1.0", reason="use new_fn instead")
   def old_fn():
       return 1

   old_fn()
   # DeprecationWarning: old_fn is deprecated since 0.2 and will be
   # removed in 1.0 (use new_fn instead)

**Parameters:**

- ``since`` — version where deprecation started.
- ``removed_in`` — planned removal version.
- ``reason`` — extra explanation.
- ``stacklevel`` — warning frame; ``2`` (default) points at the caller.

**Why ``stacklevel=2``?** Without it, the warning points at ``decorators.py``,
not at your code. Useless for debugging. With it, the warning points at the
line where **you** called the deprecated function — you can click through.

**Not cached.** Warning fires on every call. If you call the function 1000
times in a loop, you get 1000 warnings (or one per source line, depending
on Python's default filters — use ``warnings.simplefilter("always")`` in
tests to see them all).

**Works with async.**

What's next?
------------

- :doc:`examples` — real-world recipes
- :doc:`faq` — common questions
- :doc:`api` — full API reference