"""Custom exceptions for handy-decorators."""

from __future__ import annotations


class HandyError(Exception):
    """Base exception for all handy-decorators errors."""


class RetryError(HandyError):
    """Raised when a retried callable exhausts all attempts."""

    def __init__(self, func_name: str, attempts: int, last_exc: BaseException) -> None:
        self.func_name = func_name
        self.attempts = attempts
        self.last_exc = last_exc
        super().__init__(
            f"{func_name} failed after {attempts} attempts: "
            f"{type(last_exc).__name__}: {last_exc}"
        )


class RateLimitError(HandyError):
    """Raised when rate limit is exceeded and non-blocking mode is requested."""

    def __init__(self, func_name: str, retry_after: float) -> None:
        self.func_name = func_name
        self.retry_after = retry_after
        super().__init__(
            f"Rate limit exceeded for {func_name}, retry after {retry_after:.3f}s"
        )


class CacheKeyError(HandyError):
    """Raised when a cache key cannot be constructed."""


class InvalidArgumentError(HandyError, ValueError):
    """Raised when a decorator receives invalid configuration."""


class HandyTimeoutError(HandyError, TimeoutError):
    """Raised when @timeout exceeds its budget. Subclass of builtins.TimeoutError."""

    def __init__(self, func_name: str, seconds: float) -> None:
        self.func_name = func_name
        self.seconds = seconds
        super().__init__(f"{func_name} timed out after {seconds}s")