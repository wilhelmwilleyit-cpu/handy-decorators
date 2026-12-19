"""Internal helpers."""

from __future__ import annotations

import asyncio
from typing import Any


def is_async_callable(obj: Any) -> bool:
    """Return True if obj is a coroutine function (handles partials/callables)."""
    if asyncio.iscoroutinefunction(obj):
        return True
    call = getattr(obj, "__call__", None)
    return bool(call and asyncio.iscoroutinefunction(call))


def humanize_seconds(seconds: float) -> str:
    """Format seconds as human-readable duration."""
    if seconds < 1e-3:
        return f"{seconds * 1e6:.1f}µs"
    if seconds < 1:
        return f"{seconds * 1e3:.2f}ms"
    if seconds < 60:
        return f"{seconds:.3f}s"
    minutes, secs = divmod(seconds, 60)
    return f"{int(minutes)}m{secs:.1f}s"


def ensure_hashable(value: Any) -> None:
    """Validate value is hashable, raise CacheKeyError with a clear message."""
    from .exceptions import CacheKeyError

    try:
        hash(value)
    except TypeError as exc:
        raise CacheKeyError(
            f"Unhashable cache key component: {value!r}. "
            "Wrap the callable with a custom `key=` function or pass hashable args."
        ) from exc