FAQ
===

.. _faq-why-not:

Why not just use tenacity + cachetools + ...?
---------------------------------------------

You can. But:

- **5+ dependencies** instead of 0 — more supply-chain risk, more version pinning.
- **Different APIs** to learn — tenacity's ``@retry`` has different kwargs than
  cachetools' decorators. Context switching in your head.
- **No singleflight** in any of them. If you want concurrent deduplication,
  you build it yourself.
- **Async/sync parity** is uneven — some libraries support both, some require
  different decorators for each.

``handy-decorators-zmey`` gives you one consistent API, one mental model, zero deps.

.. _faq-singleflight:

How does singleflight work?
---------------------------

When N callers hit the same key simultaneously and it's a cache miss:

1. **First caller** becomes the "computer" — reserves a slot, calls the function.
2. **Other N-1 callers** become "waiters" — block on an event.
3. When the computer finishes, it sets the event and stores the result.
4. Waiters wake up and read the result.

If the computer raises, all waiters receive the same exception.

See :ref:`guide-cache` for the full walkthrough.

.. _faq-dedupe:

Why does @cache compute twice on concurrent misses?
---------------------------------------------------

Make sure ``singleflight=True`` (the default). If it's ``False``:

.. code-block:: python

   @cache(singleflight=False)   # ← disable deduplication
   def f(x): ...

Then every concurrent miss computes. Check via:

.. code-block:: python

   f.cache_info().deduped    # should be > 0 if dedup happened

Also, note that **cache hits bypass singleflight** — hits just return
immediately, no event involved. That's correct: only misses need coordination.

.. _faq-async:

Does @cache work with async?
----------------------------

Yes. ``@cache`` detects ``async def`` and uses ``asyncio.Event`` internally.
Waiter coroutines ``await`` on the event, so they don't block the event loop.

Tested with ``asyncio.gather`` on 20 concurrent awaits — result: 1 compute,
19 waiters.

.. _faq-thread-timeout:

Why doesn't @timeout kill my thread?
------------------------------------

Python has no mechanism to force-kill a thread. ``@timeout`` on sync functions
runs the function in a worker thread and abandons it on timeout — the worker
**keeps running**.

If you need real cancellation, use **async**. ``@timeout`` on ``async def``
uses ``asyncio.wait_for`` which **actually cancels** the coroutine.

.. warning::

   Do **not** use sync ``@timeout`` for CPU-bound loops that must stop.
   The worker keeps burning CPU in the background.

.. _faq-clear:

How do I clear the cache in tests?
----------------------------------

In-memory ``@cache``:

.. code-block:: python

   decorated_function.cache_clear()

``@memoize_on_disk``:

.. code-block:: python

   decorated_function.cache_clear()
   # Or in a pytest fixture, use tmp_path:
   @pytest.fixture
   def fn(tmp_path):
       @memoize_on_disk(path=str(tmp_path / "c.sqlite"))
       def f(x): ...
       yield f
       f.cache_close()

.. _faq-compose:

What order should I stack decorators?
-------------------------------------

Common patterns:

.. code-block:: python

   @timer                   # measure end-to-end
   @retry(times=3)          # retry the whole inner stack
   @timeout(seconds=5)      # each retry has a time budget
   @cache(ttl=60)           # only successful results are cached
   def fetch(url):
       ...

**Reasoning:**

- ``@timer`` outermost — measures total including retries.
- ``@retry`` outside ``@timeout`` — timeouts trigger retries.
- ``@timeout`` outside ``@cache`` — cache hits return before timeout matters.
- ``@cache`` innermost — only the actual function call is cached.

Inverse pattern (don't do this):

.. code-block:: python

   @cache(ttl=60)           # ← wrong: caches transient errors
   @retry(times=3)
   def flaky(): ...

Here, if ``flaky`` fails all 3 times, the exception is cached — wait,
no: our ``@cache`` **only caches successful results**. Exceptions propagate
without caching.

Actually both orders are safe with our implementation. But the common
recommendation is: retry **outside** cache (retries should re-attempt on
every miss).

.. _faq-multiprocess:

Can I use it in a multi-process app?
------------------------------------

**In-memory ``@cache``**: no. Each process has its own memory. Processes
don't share cache.

**``@memoize_on_disk``**: yes. SQLite WAL mode is designed for this.
Multiple processes can read and write concurrently.

**``@rate_limit``**: no. Each process has its own bucket. If you need
global rate limiting across processes, use Redis or similar.

**``@retry``, ``@timer``, ``@timeout``, ``@log_calls``, ``@deprecated``**:
yes, no shared state.

.. _faq-types:

Are type hints preserved?
-------------------------

Yes. ``handy-decorators-zmey`` uses ``ParamSpec`` (Python 3.10+) so the decorated
function keeps its original signature.

.. code-block:: python

   @cache()
   def add(a: int, b: int) -> int:
       return a + b

   reveal_type(add)   # (a: int, b: int) -> int — not (*args, **kwargs) -> Any

The package ships ``py.typed`` (PEP 561), so mypy and IDE completion see
the types out of the box.

.. _faq-source:

Where is the source code?
-------------------------

- Repository: https://github.com/your-username/handy-decorators
- Every function in the API reference has a ``[source]`` link (via ``viewcode``).
- Documentation: https://handy-decorators.readthedocs.io/