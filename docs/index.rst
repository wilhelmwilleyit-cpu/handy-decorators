Welcome to handy-decorators-zmey
================================

**Production-grade, zero-dependency decorators for Python.**
Sync + async. Thread-safe. Singleflight cache. 61 tests.

.. code-block:: python

   from handy import timer, retry, cache, rate_limit, timeout

   @timer
   @retry(times=3, backoff=2)
   @cache(ttl=60, maxsize=128)
   def fetch(url: str) -> bytes:
       ...

Why handy-decorators-zmey?
--------------------------

A typical Python project pulls in 5+ tiny libraries just for basic decorators:
``tenacity`` for retry, ``cachetools`` for cache, ``loguru`` for logging,
``func-timeout`` for timeouts, ``ratelimit`` for rate limiting.
**handy-decorators-zmey replaces them all — with zero dependencies.**

- **Zero runtime dependencies.** Pure stdlib.
- **Type-safe.** ``ParamSpec`` preserves function signatures for mypy strict and IDEs.
- **Sync + async.** Every decorator works with both ``def`` and ``async def``.
- **Thread-safe.** ``RLock``, ``threading.Event``, token buckets.
- **Singleflight in @cache.** 20 concurrent calls → 1 computation.
- **Introspectable.** ``functools.wraps``, ``__wrapped__``, ``__name__``, ``__doc__``.

Install in one line
-------------------

.. code-block:: bash

   pip install handy-decorators-zmey

Python 3.10+. No runtime dependencies.

What's inside
-------------

.. list-table::
   :header-rows: 1
   :widths: 25 75

   * - Decorator
     - What it does
   * - :ref:`@timer <guide-timer>`
     - Log execution time (sync + async).
   * - :ref:`@retry <guide-retry>`
     - Retry on exception with backoff, jitter, hook.
   * - :ref:`@cache <guide-cache>`
     - Thread-safe LRU + TTL + singleflight.
   * - :ref:`@memoize_on_disk <guide-disk>`
     - SQLite-backed persistent cache.
   * - :ref:`@rate_limit <guide-rate>`
     - Token-bucket limiter with burst and non-blocking modes.
   * - :ref:`@timeout <guide-timeout>`
     - Hard (async) or soft (sync) time budget.
   * - :ref:`@log_calls <guide-log>`
     - Structured call logging with truncation.
   * - :ref:`@deprecated <guide-deprecated>`
     - ``DeprecationWarning`` with proper ``stacklevel``.

.. toctree::
   :maxdepth: 2
   :caption: Getting started
   :hidden:

   installation
   quickstart

.. toctree::
   :maxdepth: 2
   :caption: User guide
   :hidden:

   guide
   examples
   faq

.. toctree::
   :maxdepth: 1
   :caption: Reference
   :hidden:

   api
   changelog

Indices and tables
------------------

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`