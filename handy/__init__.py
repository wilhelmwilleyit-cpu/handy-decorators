"""handy-decorators: production-grade decorators, zero dependencies."""

from .decorators import (
    CacheInfo,
    cache,
    deprecated,
    log_calls,
    memoize_on_disk,
    rate_limit,
    retry,
    timeout,
    timer,
)
from .exceptions import (
    CacheKeyError,
    HandyError,
    HandyTimeoutError,
    InvalidArgumentError,
    RateLimitError,
    RetryError,
)

__version__ = "0.4.0"
__all__ = [
    "CacheInfo",
    "CacheKeyError",
    "HandyError",
    "HandyTimeoutError",
    "InvalidArgumentError",
    "RateLimitError",
    "RetryError",
    "cache",
    "deprecated",
    "log_calls",
    "memoize_on_disk",
    "rate_limit",
    "retry",
    "timeout",
    "timer",
]