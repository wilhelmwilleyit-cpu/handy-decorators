Examples
========

Real-world recipes. Each one is self-contained — copy-paste and adapt.

HTTP client with retry, timeout, and rate limiting
--------------------------------------------------

A robust API wrapper that won't hammer the server and recovers from
transient failures.

.. code-block:: python

   from handy import rate_limit, retry, timeout, timer
   import requests

   class ApiClient:
       @timer
       @retry(times=5, delay=1, backoff=2, jitter=0.1)
       @timeout(seconds=10)
       @rate_limit(calls=10, period=1.0, burst=20)
       def get(self, url: str) -> dict:
           return requests.get(url, timeout=5).json()

   client = ApiClient()
   data = client.get("https://api.example.com/items/42")

**Why this order (top-down):**

1. ``@timer`` — outermost, measures full call including retries.
2. ``@retry`` — retries a timed-out or failed call.
3. ``@timeout`` — each attempt gets 10s max.
4. ``@rate_limit`` — every attempt (including retries) consumes a token.

Cached expensive computation
----------------------------

Computing a hash of a large file — persisted between runs, shared across
multiple workers.

.. code-block:: python

   from handy import memoize_on_disk
   import hashlib

   @memoize_on_disk(path="hashes.sqlite", ttl=86400)
   def file_hash(path: str) -> str:
       with open(path, "rb") as f:
           return hashlib.sha256(f.read()).hexdigest()

   # First run: computes (~1s for a 100MB file)
   h = file_hash("data.parquet")

   # Next process: instant (reads from SQLite)
   h = file_hash("data.parquet")

Disk cache is safe to share across processes thanks to SQLite WAL mode.

FastAPI endpoint with cache and singleflight
--------------------------------------------

Many concurrent users hitting the same expensive endpoint — singleflight
prevents thundering herd.

.. code-block:: python

   from fastapi import FastAPI
   from handy import cache, retry, timeout
   import httpx

   app = FastAPI()

   @cache(ttl=30, maxsize=1000)         # 30s cache, 1000 keys max
   @retry(times=3, delay=0.5)
   @timeout(seconds=5)
   async def fetch_user(user_id: int) -> dict:
       async with httpx.AsyncClient() as client:
           r = await client.get(f"https://api.example.com/users/{user_id}")
           r.raise_for_status()
           return r.json()

   @app.get("/users/{user_id}")
   async def get_user(user_id: int):
       return await fetch_user(user_id)

**What happens under load:** 100 requests for the same ``user_id`` arrive
simultaneously. Singleflight sends **one** HTTP request to the upstream API.
The other 99 wait for that result. On success, all 100 get the same data.
Cache holds it for 30s. Next 30s: instant hits.

Async batch processor with rate limit
-------------------------------------

Process a list of items with per-item rate limiting and error recovery.

.. code-block:: python

   import asyncio
   from handy import rate_limit, retry, timeout

   @rate_limit(calls=100, period=1.0, burst=200)
   @retry(times=3, delay=0.5)
   @timeout(seconds=5)
   async def process_item(item: dict) -> dict:
       # ... your processing
       return item

   async def main(items: list[dict]):
       results = await asyncio.gather(
           *[process_item(item) for item in items],
           return_exceptions=True,   # don't stop on first failure
       )
       ok = [r for r in results if not isinstance(r, Exception)]
       failed = [r for r in results if isinstance(r, Exception)]
       print(f"ok={len(ok)}, failed={len(failed)}")

   asyncio.run(main(my_items))

**Singleflight with shared keys:**

If two items have the same key (say, ``user_id=42``), you can deduplicate
expensive calls:

.. code-block:: python

   @cache(ttl=60)
   async def fetch_profile(user_id: int) -> dict:
       return await api.get(f"/users/{user_id}")

   # 100 items, all for user 42:
   items = [{"user_id": 42} for _ in range(100)]
   await asyncio.gather(*[fetch_profile(i["user_id"]) for i in items])
   # → 1 API call, 99 waiters

Graceful deprecation with warnings
----------------------------------

Mark old functions as deprecated and turn warnings into errors in CI.

.. code-block:: python

   from handy import deprecated

   @deprecated(since="0.5", removed_in="1.0", reason="use new_api()")
   def old_api(x: int) -> int:
       return new_api(x)

**In CI:**

.. code-block:: bash

   python -W error::DeprecationWarning -m pytest

Any call to ``old_api`` in the test suite becomes a failure. Forces the team
to migrate before the removal version.

Testing code that uses @cache
-----------------------------

Clear cache between tests to avoid cross-test contamination.

.. code-block:: python

   import pytest

   @cache()
   def slow_lookup(id: int) -> dict:
       ...

   @pytest.fixture(autouse=True)
   def clear_cache():
       slow_lookup.cache_clear()
       yield
       slow_lookup.cache_clear()

For ``@memoize_on_disk`` — use a fresh temp path per test:

.. code-block:: python

   @pytest.fixture
   def disk_cache(tmp_path):
       @memoize_on_disk(path=str(tmp_path / "cache.sqlite"))
       def f(x):
           return x * 2
       yield f
       f.cache_close()