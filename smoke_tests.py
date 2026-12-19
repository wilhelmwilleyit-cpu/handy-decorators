"""
Self-contained test suite for handy-decorators-zmey. Zero external dependencies.

Run: python smoke_tests.py
"""

from __future__ import annotations

import asyncio
import logging
import os
import pickle
import random
import tempfile
import threading
import time
import warnings
from contextlib import contextmanager

from handy import (
    CacheKeyError,
    HandyTimeoutError,
    InvalidArgumentError,
    RateLimitError,
    RetryError,
    cache,
    deprecated,
    log_calls,
    memoize_on_disk,
    rate_limit,
    retry,
    timeout,
    timer,
)


# ============================================================
# Test framework (tiny)
# ============================================================
TESTS: list = []


def test(fn):
    TESTS.append(fn)
    return fn


@contextmanager
def raises(exc_type, match: str | None = None):
    try:
        yield
    except exc_type as e:
        if match is not None and match not in str(e):
            raise AssertionError(f"expected {match!r} in {str(e)!r}") from None
        return
    except Exception as e:
        raise AssertionError(
            f"expected {exc_type.__name__}, got {type(e).__name__}: {e}"
        ) from None
    raise AssertionError(f"expected {exc_type.__name__}, nothing raised")


@contextmanager
def capture_warnings():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        yield caught


@contextmanager
def capture_logs(logger_name="handy", level=logging.DEBUG):
    records: list[logging.LogRecord] = []
    logger = logging.getLogger(logger_name)

    class _H(logging.Handler):
        def emit(self, record):
            records.append(record)

    handler = _H()
    old_level = logger.level
    logger.setLevel(level)
    logger.addHandler(handler)
    try:
        yield records
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)


@contextmanager
def patch_attr(obj, name, new_value):
    old = getattr(obj, name)
    setattr(obj, name, new_value)
    try:
        yield
    finally:
        setattr(obj, name, old)


# ============================================================
# @timer
# ============================================================
@test
def test_timer_sync():
    @timer
    def add(a, b):
        return a + b

    with capture_logs(level=logging.INFO) as records:
        assert add(2, 3) == 5
    messages = [r.getMessage() for r in records]
    assert any("add" in m and "took" in m for m in messages)


@test
def test_timer_async():
    async def run():
        @timer
        async def add(a, b):
            await asyncio.sleep(0)
            return a + b

        with capture_logs(level=logging.INFO) as records:
            assert await add(1, 2) == 3
        messages = [r.getMessage() for r in records]
        assert any("add" in m for m in messages)
    asyncio.run(run())


@test
def test_timer_metadata():
    @timer
    def foo():
        """docs here"""
        return 1

    assert foo.__name__ == "foo"
    assert foo.__doc__ == "docs here"
    assert foo.__wrapped__() == 1


@test
def test_timer_exception():
    @timer
    def boom():
        raise ValueError("x")

    with capture_logs(level=logging.INFO) as records:
        with raises(ValueError):
            boom()
    assert any("boom" in r.getMessage() for r in records)


# ============================================================
# @retry
# ============================================================
@test
def test_retry_success_after_failures():
    calls = {"n": 0}

    @retry(times=3, delay=0)
    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise ValueError("boom")
        return "ok"

    assert flaky() == "ok"
    assert calls["n"] == 3




@test
def test_retry_exhausts_v2():
    @retry(times=2, delay=0)
    def always_fails():
        raise RuntimeError("nope")

    try:
        always_fails()
        raise AssertionError("should have raised RetryError")
    except RetryError as e:
        assert e.attempts == 2
        assert isinstance(e.last_exc, RuntimeError)
        assert isinstance(e.__cause__, RuntimeError)


@test
def test_retry_only_specified_exceptions():
    calls = {"n": 0}

    @retry(times=3, delay=0, exceptions=(KeyError,))
    def wrong():
        calls["n"] += 1
        raise ValueError("not caught")

    with raises(ValueError):
        wrong()
    assert calls["n"] == 1


@test
def test_retry_backoff():
    sleeps: list[float] = []

    @retry(times=3, delay=0.1, backoff=2.0)
    def always_fails():
        raise RuntimeError("x")

    with patch_attr(time, "sleep", lambda s: sleeps.append(s)):
        try:
            always_fails()
        except RetryError:
            pass
    assert sleeps == [0.1, 0.2], f"got {sleeps}"


@test
def test_retry_max_delay():
    sleeps: list[float] = []

    @retry(times=5, delay=0.1, backoff=10.0, max_delay=0.5)
    def fails():
        raise RuntimeError()

    with patch_attr(time, "sleep", lambda s: sleeps.append(s)):
        try:
            fails()
        except RetryError:
            pass
    assert all(s <= 0.5 for s in sleeps), f"got {sleeps}"


@test
def test_retry_on_retry_hook():
    seen: list[int] = []

    @retry(times=3, delay=0, on_retry=lambda n, e: seen.append(n))
    def fails():
        raise RuntimeError()

    try:
        fails()
    except RetryError:
        pass
    assert seen == [1, 2]


@test
def test_retry_invalid_args():
    with raises(InvalidArgumentError):
        retry(times=0)
    with raises(InvalidArgumentError):
        retry(delay=-1)
    with raises(InvalidArgumentError):
        retry(jitter=2.0)


@test
def test_retry_async():
    async def run():
        async def fake_sleep(_):
            pass
        with patch_attr(asyncio, "sleep", fake_sleep):
            calls = {"n": 0}

            @retry(times=3, delay=0)
            async def flaky():
                calls["n"] += 1
                if calls["n"] < 2:
                    raise ValueError()
                return "ok"

            assert await flaky() == "ok"
            assert calls["n"] == 2
    asyncio.run(run())


# ============================================================
# @cache
# ============================================================
@test
def test_cache_basic():
    calls = {"n": 0}

    @cache()
    def heavy(x):
        calls["n"] += 1
        return x * 2

    assert heavy(5) == 10
    assert heavy(5) == 10
    assert calls["n"] == 1
    info = heavy.cache_info()
    assert info.hits == 1
    assert info.misses == 1
    assert info.currsize == 1


@test
def test_cache_kwargs():
    calls = {"n": 0}

    @cache()
    def f(a, b=0):
        calls["n"] += 1
        return a + b

    f(1, b=2)
    f(1, b=3)
    assert calls["n"] == 2


@test
def test_cache_ttl():
    t = {"now": 100.0}
    calls = {"n": 0}

    @cache(ttl=10)
    def f(x):
        calls["n"] += 1
        return x

    with patch_attr(time, "monotonic", lambda: t["now"]):
        f(1)
        t["now"] += 5
        f(1)
        assert calls["n"] == 1
        t["now"] += 6  # total 11 → expired
        f(1)
        assert calls["n"] == 2


@test
def test_cache_lru():
    calls: list[int] = []

    @cache(maxsize=2)
    def f(x):
        calls.append(x)
        return x

    f(1); f(2); f(1)  # 1 is now MRU
    f(3)              # evicts 2, not 1
    assert f.cache_info().currsize == 2
    f(1)              # hit
    assert calls.count(1) == 1, f"calls={calls}"


@test
def test_cache_clear():
    @cache()
    def f(x):
        return x

    f(1)
    f.cache_clear()
    info = f.cache_info()
    assert info.currsize == 0
    assert info.hits == 0
    assert info.misses == 0


@test
def test_cache_custom_key():
    calls = {"n": 0}

    @cache(key=lambda x, y: x)
    def f(x, y):
        calls["n"] += 1
        return (x, y)

    f(1, "a")
    f(1, "b")
    assert calls["n"] == 1


@test
def test_cache_unhashable():
    @cache()
    def f(x):
        return x

    with raises(CacheKeyError):
        f([1, 2, 3])


@test
def test_cache_invalid_config():
    with raises(InvalidArgumentError):
        cache(ttl=0)
    with raises(InvalidArgumentError):
        cache(maxsize=0)


@test
def test_cache_threads():
    results: list[int] = []
    results_lock = threading.Lock()
    errors: list[Exception] = []

    @cache()
    def slow(x):
        time.sleep(0.02)
        return x * 2

    def worker():
        try:
            r = slow(1)
            with results_lock:
                results.append(r)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors, f"errors: {errors}"
    assert len(results) == 20
    assert all(r == 2 for r in results)
    assert slow.cache_info().currsize == 1
    info = slow.cache_info()
    print(f"    (calls={info.misses}, hits={info.hits}, currsize={info.currsize})")


@test
def test_cache_async():
    async def run():
        calls = {"n": 0}

        @cache()
        async def f(x):
            calls["n"] += 1
            await asyncio.sleep(0)
            return x * 3

        assert await f(2) == 6
        assert await f(2) == 6
        assert calls["n"] == 1
    asyncio.run(run())


# ============================================================
# @rate_limit
# ============================================================
@test
def test_rate_limit_blocks():
    @rate_limit(calls=2, period=0.2)
    def f():
        return 1

    start = time.monotonic()
    for _ in range(3):
        f()
    elapsed = time.monotonic() - start
    # token bucket: 2 burst + wait 1 token = 0.1s
    assert elapsed >= 0.09, f"got {elapsed}"


@test
def test_rate_limit_under():
    @rate_limit(calls=10, period=1.0)
    def f():
        return 1

    start = time.monotonic()
    for _ in range(10):
        f()
    elapsed = time.monotonic() - start
    assert elapsed < 0.1, f"got {elapsed}"


@test
def test_rate_limit_non_blocking():
    @rate_limit(calls=1, period=10, blocking=False)
    def f():
        return 1

    assert f() == 1
    try:
        f()
        raise AssertionError("should have raised RateLimitError")
    except RateLimitError as e:
        assert e.retry_after > 0


@test
def test_rate_limit_burst():
    @rate_limit(calls=1, period=1.0, burst=3, blocking=False)
    def f():
        return 1

    for _ in range(3):
        f()
    try:
        f()
        raise AssertionError("should have raised RateLimitError")
    except RateLimitError:
        pass


@test
def test_rate_limit_invalid():
    with raises(InvalidArgumentError):
        rate_limit(calls=0)
    with raises(InvalidArgumentError):
        rate_limit(calls=1, period=0)
    with raises(InvalidArgumentError):
        rate_limit(calls=1, burst=0)


@test
def test_rate_limit_async():
    async def run():
        @rate_limit(calls=10, period=1.0)
        async def f():
            return 1

        assert await f() == 1
    asyncio.run(run())


# ============================================================
# @log_calls
# ============================================================
@test
def test_log_calls_success():
    @log_calls(level=logging.INFO)
    def add(a, b):
        return a + b

    with capture_logs(level=logging.INFO) as records:
        assert add(1, 2) == 3
    messages = [r.getMessage() for r in records]
    assert any("add" in m and "returned" in m for m in messages)


@test
def test_log_calls_exception():
    @log_calls(level=logging.INFO)
    def bad():
        raise ValueError("kaboom")

    with capture_logs(level=logging.INFO) as records:
        with raises(ValueError):
            bad()
    messages = [r.getMessage() for r in records]
    assert any("raised ValueError" in m for m in messages)


@test
def test_log_calls_truncate():
    @log_calls(level=logging.INFO, max_arg_len=10)
    def f(x):
        return x

    with capture_logs(level=logging.INFO) as records:
        f("a" * 1000)
    messages = [r.getMessage() for r in records]
    assert any("…" in m for m in messages)


@test
def test_log_calls_async():
    async def run():
        @log_calls(level=logging.INFO)
        async def f(x):
            return x

        with capture_logs(level=logging.INFO) as records:
            assert await f(1) == 1
        assert any("f" in r.getMessage() for r in records)
    asyncio.run(run())


# ============================================================
# @timeout
# ============================================================
@test
def test_timeout_returns():
    @timeout(seconds=1.0)
    def fast(x):
        return x * 2

    assert fast(3) == 6


@test
def test_timeout_sync_raises():
    @timeout(seconds=0.05)
    def slow():
        time.sleep(1.0)
        return 1

    try:
        slow()
        raise AssertionError("should have raised HandyTimeoutError")
    except HandyTimeoutError as e:
        assert e.seconds == 0.05
        assert e.func_name == "slow"


@test
def test_timeout_inner_exception():
    @timeout(seconds=1.0)
    def boom():
        raise ValueError("inner")

    with raises(ValueError, match="inner"):
        boom()


@test
def test_timeout_no_thread():
    @timeout(seconds=1.0, use_thread=False)
    def fast():
        return 42

    assert fast() == 42


@test
def test_timeout_no_thread_overrun():
    @timeout(seconds=0.01, use_thread=False)
    def slow():
        time.sleep(0.05)
        return 1

    with raises(HandyTimeoutError):
        slow()


@test
def test_timeout_async_ok():
    async def run():
        @timeout(seconds=1.0)
        async def fast(x):
            await asyncio.sleep(0.01)
            return x + 1

        assert await fast(1) == 2
    asyncio.run(run())


@test
def test_timeout_async_cancel():
    async def run():
        @timeout(seconds=0.05)
        async def slow():
            await asyncio.sleep(1.0)
            return 1

        with raises(HandyTimeoutError):
            await slow()
    asyncio.run(run())


@test
def test_timeout_invalid():
    with raises(InvalidArgumentError):
        timeout(seconds=0)
    with raises(InvalidArgumentError):
        timeout(seconds=-1)


# ============================================================
# @deprecated
# ============================================================
@test
def test_deprecated_sync():
    @deprecated(since="0.2", removed_in="1.0", reason="use new_fn")
    def old_fn():
        return 1

    with capture_warnings() as caught:
        assert old_fn() == 1

    assert len(caught) == 1
    w = caught[0]
    assert issubclass(w.category, DeprecationWarning)
    msg = str(w.message)
    assert "old_fn" in msg
    assert "since 0.2" in msg
    assert "removed in 1.0" in msg
    assert "use new_fn" in msg


@test
def test_deprecated_async():
    async def run():
        @deprecated(since="0.2")
        async def old_async():
            return 7

        with capture_warnings() as caught:
            assert await old_async() == 7
        assert len(caught) == 1
        assert issubclass(caught[0].category, DeprecationWarning)
    asyncio.run(run())


@test
def test_deprecated_stacklevel():
    @deprecated(since="0.1")
    def old():
        return 1

    with capture_warnings() as caught:
        old()

    assert caught[0].filename == __file__, (
        f"expected {__file__}, got {caught[0].filename}"
    )


@test
def test_deprecated_metadata():
    @deprecated()
    def f():
        """docs"""
        return 1

    assert f.__name__ == "f"
    assert f.__doc__ == "docs"


# ============================================================
# @memoize_on_disk
# ============================================================
@test
def test_disk_basic():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "cache.sqlite")
        calls = {"n": 0}

        @memoize_on_disk(path=db)
        def heavy(x):
            calls["n"] += 1
            return x * 2

        assert heavy(5) == 10
        assert heavy(5) == 10
        assert calls["n"] == 1
        assert heavy.cache_size() == 1
        heavy.cache_close()


@test
def test_disk_persists():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "cache.sqlite")
        calls = {"n": 0}

        def make():
            @memoize_on_disk(path=db)
            def heavy(x):
                calls["n"] += 1
                return x * 2
            return heavy

        h1 = make()
        assert h1(5) == 10
        h1.cache_close()

        h2 = make()
        assert h2(5) == 10
        assert calls["n"] == 1
        h2.cache_close()


@test
def test_disk_ttl():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "cache.sqlite")
        calls = {"n": 0}

        @memoize_on_disk(path=db, ttl=0.1)
        def heavy(x):
            calls["n"] += 1
            return x

        heavy(1)
        heavy(1)
        assert calls["n"] == 1
        time.sleep(0.15)
        heavy(1)
        assert calls["n"] == 2
        heavy.cache_close()


@test
def test_disk_lru():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "cache.sqlite")

        @memoize_on_disk(path=db, maxsize=2)
        def f(x):
            return x

        f(1); f(2); f(3)
        assert f.cache_size() == 2
        f.cache_close()


@test
def test_disk_clear():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "cache.sqlite")

        @memoize_on_disk(path=db)
        def f(x):
            return x

        f(1); f(2)
        assert f.cache_size() == 2
        f.cache_clear()
        assert f.cache_size() == 0
        f.cache_close()


@test
def test_disk_unpicklable_key():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "cache.sqlite")

        @memoize_on_disk(path=db)
        def f(x):
            return 1

        class Weird:
            def __reduce__(self):
                raise pickle.PicklingError("nope")

        with raises(CacheKeyError):
            f(Weird())
        f.cache_close()


@test
def test_disk_unpicklable_value():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "cache.sqlite")

        @memoize_on_disk(path=db)
        def f(x):
            return lambda y: y  # unpicklable

        try:
            f(1)
            raise AssertionError("should have raised")
        except (pickle.PicklingError, AttributeError, TypeError):
            pass
        f.cache_close()


@test
def test_disk_async():
    async def run():
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "cache.sqlite")
            calls = {"n": 0}

            @memoize_on_disk(path=db)
            async def f(x):
                calls["n"] += 1
                await asyncio.sleep(0)
                return x * 3

            assert await f(2) == 6
            assert await f(2) == 6
            assert calls["n"] == 1
            f.cache_close()
    asyncio.run(run())


@test
def test_disk_invalid_config():
    with raises(InvalidArgumentError):
        memoize_on_disk(ttl=0)
    with raises(InvalidArgumentError):
        memoize_on_disk(maxsize=0)


# ============================================================
# Composition + property test
# ============================================================
@test
def test_composition():
    calls = {"n": 0}

    @timer
    @retry(times=2, delay=0)
    @cache()
    def work(x):
        calls["n"] += 1
        return x * 10

    assert work(2) == 20
    assert work(2) == 20
    assert calls["n"] == 1


@test
def test_property_cache_transparency():
    """Cache must be transparent: result identical to uncached function."""
    @cache(maxsize=16)
    def cached_add(x, y):
        return x + y

    rng = random.Random(42)
    for _ in range(200):
        a = rng.randint(-1000, 1000)
        b = rng.randint(-1000, 1000)
        assert cached_add(a, b) == a + b
        assert cached_add(a, b) == a + b


# ============================================================
# Runner
# ============================================================
def run_all() -> int:
    passed = 0
    failed: list[tuple[str, Exception]] = []

    for fn in TESTS:
        name = fn.__name__
        try:
            fn()
            print(f"✓ {name}")
            passed += 1
        except Exception as e:
            print(f"✗ {name}: {type(e).__name__}: {e}")
            failed.append((name, e))

    print()
    print("=" * 60)
    if failed:
        print(f"FAILED: {len(failed)}/{len(TESTS)}")
        for name, exc in failed:
            print(f"  - {name}: {type(exc).__name__}: {exc}")
        return 1
    print(f"ALL PASSED: {passed}/{len(TESTS)}")
    return 0




# ============================================================
# Singleflight tests
# ============================================================
@test
def test_cache_singleflight_sync():
    """20 concurrent calls -> 1 computation."""
    calls = [0]
    lock = threading.Lock()

    @cache()
    def slow(x):
        with lock:
            calls[0] += 1
        time.sleep(0.05)
        return x * 2

    results = [None] * 20

    def worker(i):
        results[i] = slow(1)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls[0] == 1, f"expected 1 compute, got {calls[0]}"
    assert all(r == 2 for r in results), f"results={results}"
    info = slow.cache_info()
    assert info.deduped == 19, f"expected 19 deduped, got {info.deduped}"
    print(f"    (computes=1, deduped=19, hits={info.hits}, misses={info.misses})")


@test
def test_cache_singleflight_async():
    async def run():
        calls = [0]

        @cache()
        async def slow(x):
            calls[0] += 1
            await asyncio.sleep(0.05)
            return x * 2

        results = await asyncio.gather(*[slow(1) for _ in range(20)])
        assert calls[0] == 1, f"expected 1 compute, got {calls[0]}"
        assert all(r == 2 for r in results)
        assert slow.cache_info().deduped == 19

    asyncio.run(run())


@test
def test_cache_singleflight_exception():
    """Exception in computer propagates to all waiters."""
    calls = [0]
    lock = threading.Lock()

    @cache()
    def failing(x):
        with lock:
            calls[0] += 1
        time.sleep(0.05)
        raise ValueError("boom")

    errors = [None] * 10

    def worker(i):
        try:
            failing(1)
        except ValueError as e:
            errors[i] = e

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls[0] == 1, f"expected 1 compute, got {calls[0]}"
    assert all(isinstance(e, ValueError) for e in errors), f"errors={errors}"


@test
def test_cache_singleflight_disabled():
    """With singleflight=False, all concurrent calls compute."""
    calls = [0]
    lock = threading.Lock()

    @cache(singleflight=False)
    def slow(x):
        with lock:
            calls[0] += 1
        time.sleep(0.05)
        return x * 2

    def worker():
        slow(1)

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls[0] == 10, f"expected 10 computes, got {calls[0]}"


@test
def test_cache_singleflight_hits_bypass():
    """Cache hits should not trigger singleflight."""
    @cache()
    def f(x):
        return x * 2

    f(1)
    info = f.cache_info()
    assert info.misses == 1
    assert info.hits == 0
    assert info.deduped == 0

    f(1)
    f(1)
    info = f.cache_info()
    assert info.hits == 2
    assert info.deduped == 0


@test
def test_cache_reentrancy_no_deadlock():
    """Reentrant call with same key should not deadlock."""
    state = {"calls": 0}

    @cache()
    def f(x):
        state["calls"] += 1
        if state["calls"] == 1:
            return f(x)
        return x * 2

    result = f(5)
    assert result == 10, f"got {result}"
    assert state["calls"] == 2, f"calls={state['calls']}"


if __name__ == "__main__":
    raise SystemExit(run_all())





