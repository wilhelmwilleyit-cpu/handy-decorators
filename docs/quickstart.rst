Quickstart
==========

This tutorial gets you from ``pip install`` to a working decorated function
in five minutes. No prior knowledge of ``handy-decorators-zmey`` is needed.

Step 1: install
---------------

.. code-block:: bash

   pip install handy-decorators-zmey

Step 2: your first decorator
----------------------------

Let's start with ``@timer`` — the simplest one.

.. code-block:: python

   import logging
   import time
   from handy import timer

   logging.basicConfig(level=logging.INFO)

   @timer
   def slow_function() -> int:
       time.sleep(0.5)
       return 42

   result = slow_function()
   # INFO handy: slow_function took 500.5ms
   print(result)  # 42

That's it. The return value is unchanged, exceptions propagate, but you get
a log line for free.

Step 3: cache expensive results
-------------------------------

``@cache`` remembers function results in memory. Second call with the same
arguments returns instantly.

.. code-block:: python

   from handy import cache

   @cache(ttl=60, maxsize=128)
   def expensive(n: int) -> int:
       time.sleep(1)
       return n * n

   expensive(5)             # ~1 second
   expensive(5)             # instant (cache hit)
   expensive.cache_info()
   # CacheInfo(hits=1, misses=1, currsize=1, maxsize=128, deduped=0)

**Why singleflight matters.** If 20 threads call ``expensive(5)`` at the
same instant, only **one** actually runs the function. The other 19 wait
for that one result. This is called *singleflight* — see :ref:`guide-cache`.

Step 4: retry on failure
------------------------

Wrap flaky network calls with ``@retry``:

.. code-block:: python

   from handy import retry
   import requests

   @retry(times=5, delay=1, backoff=2, jitter=0.1)
   def fetch(url: str) -> bytes:
       return requests.get(url, timeout=5).content

   data = fetch("https://example.com")

If all 5 attempts fail, ``RetryError`` is raised — with ``.attempts`` and
``.last_exc`` attributes for debugging.

Step 5: rate limit API calls
----------------------------

Don't hammer an API. ``@rate_limit`` uses a token bucket:

.. code-block:: python

   from handy import rate_limit

   @rate_limit(calls=10, period=1.0, burst=20)
   def call_api(endpoint: str) -> dict:
       return requests.get(endpoint).json()

   for i in range(50):
       call_api(f"https://api.example.com/items/{i}")

At most 10 calls per second on average, with bursts up to 20 allowed.
No blocking more than a token's worth of time.

Step 6: compose decorators
--------------------------

Stack them — order matters:

.. code-block:: python

   from handy import cache, retry, timeout, timer

   @timer
   @retry(times=3, delay=1)
   @timeout(seconds=10)
   @cache(ttl=60)
   def fetch_expensive(url: str) -> bytes:
       ...

Read this stack **top-down**: outer decorator wraps inner one.

1. ``@timer`` wraps everything — measures total time including retries.
2. ``@retry`` wraps ``@timeout`` — so a timeout triggers a retry.
3. ``@timeout`` wraps ``@cache`` — cache hits finish instantly anyway.
4. ``@cache`` wraps the actual function — only computed results are cached.

**Rule of thumb**: retry **outside** cache (retries should re-attempt on
every miss), timer **outermost** (measure end-to-end), timeout **inside**
retry (each attempt gets its own budget).

Where to next?
--------------

- :doc:`guide` — every decorator explained in detail
- :doc:`examples` — real-world recipes
- :doc:`faq` — common questions
- :doc:`api` — full API reference