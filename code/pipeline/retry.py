"""
Retry utilities and custom exceptions for the pipeline.
"""

import logging
from typing import Callable, Any, TypeVar, Optional
from functools import wraps
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
    after_log
)

logger = logging.getLogger(__name__)

T = TypeVar('T')


# =============================================================================
# Custom Exceptions
# =============================================================================

class PipelineError(Exception):
    """Base exception for pipeline errors."""
    pass


class LLMError(PipelineError):
    """LLM API error."""
    pass


class LLMRateLimitError(LLMError):
    """LLM rate limit exceeded."""
    pass


class LLMTimeoutError(LLMError):
    """LLM request timeout."""
    pass


class ValidationError(PipelineError):
    """Validation error with details."""
    def __init__(self, message: str, errors: list = None):
        super().__init__(message)
        self.errors = errors or []


class IngestionError(PipelineError):
    """Document ingestion error."""
    pass


class DeliveryError(PipelineError):
    """Delivery to downstream system failed."""
    pass


class ConfigurationError(PipelineError):
    """Configuration error."""
    pass


# =============================================================================
# Retry Decorators
# =============================================================================

def with_retry(
    max_attempts: int = 3,
    base_wait: float = 1.0,
    max_wait: float = 60.0,
    exceptions: tuple = (Exception,),
    on_retry: Callable = None
):
    """
    Decorator for adding retry logic to functions.

    Usage:
        @with_retry(max_attempts=3, exceptions=(requests.RequestException,))
        def call_api():
            ...
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs) -> T:
            @retry(
                wait=wait_exponential(multiplier=base_wait, min=base_wait, max=max_wait),
                stop=stop_after_attempt(max_attempts),
                retry=retry_if_exception_type(exceptions),
                before_sleep=before_sleep_log(logger, logging.WARNING),
                after=after_log(logger, logging.INFO),
                reraise=True
            )
            def retried_func():
                return func(*args, **kwargs)

            return retried_func()

        return wrapper
    return decorator


def async_with_retry(
    max_attempts: int = 3,
    base_wait: float = 1.0,
    max_wait: float = 60.0,
    exceptions: tuple = (Exception,)
):
    """Async version of retry decorator."""
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            from tenacity import AsyncRetrying

            async for attempt in AsyncRetrying(
                wait=wait_exponential(multiplier=base_wait, min=base_wait, max=max_wait),
                stop=stop_after_attempt(max_attempts),
                retry=retry_if_exception_type(exceptions),
                before_sleep=before_sleep_log(logger, logging.WARNING),
                after=after_log(logger, logging.INFO),
                reraise=True
            ):
                with attempt:
                    return await func(*args, **kwargs)

        return wrapper
    return decorator


# =============================================================================
# Circuit Breaker Pattern
# =============================================================================

class CircuitBreaker:
    """
    Circuit breaker for external service calls.
    Prevents cascading failures when a service is down.
    """

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_timeout: float = 60.0,
        expected_exception: type = Exception
    ):
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.expected_exception = expected_exception
        self.failure_count = 0
        self.last_failure_time: Optional[float] = None
        self.state = 'closed'  # closed, open, half-open

    def call(self, func: Callable[..., T], *args, **kwargs) -> T:
        """Execute function with circuit breaker protection."""
        if self.state == 'open':
            if self._should_attempt_recovery():
                self.state = 'half-open'
                logger.info("Circuit breaker entering half-open state")
            else:
                raise PipelineError(f"Circuit breaker OPEN - failing fast for {func.__name__}")

        try:
            result = func(*args, **kwargs)
            self._on_success()
            return result
        except self.expected_exception as e:
            self._on_failure()
            raise

    def _should_attempt_recovery(self) -> bool:
        import time
        return (time.time() - self.last_failure_time) >= self.recovery_timeout

    def _on_success(self):
        self.failure_count = 0
        self.state = 'closed'

    def _on_failure(self):
        import time
        self.failure_count += 1
        self.last_failure_time = time.time()
        if self.failure_count >= self.failure_threshold:
            self.state = 'open'
            logger.warning(f"Circuit breaker OPENED after {self.failure_count} failures")

    def reset(self):
        """Manually reset the circuit breaker."""
        self.failure_count = 0
        self.last_failure_time = None
        self.state = 'closed'


# =============================================================================
# Idempotency Utilities
# =============================================================================

def generate_idempotency_key(*parts: str) -> str:
    """Generate deterministic idempotency key from parts."""
    import hashlib
    content = ':'.join(str(p) for p in parts)
    return hashlib.sha256(content.encode()).hexdigest()[:32]


class IdempotencyStore:
    """
    Store for tracking processed idempotency keys.
    Uses Redis in production, in-memory for development.
    """

    def __init__(self, redis_client=None, ttl_seconds: int = 86400 * 7):  # 7 days
        self.redis = redis_client
        self.ttl = ttl_seconds
        self._memory_store = set()  # Fallback for dev

    def check_and_set(self, key: str) -> bool:
        """
        Check if key exists, set if not.
        Returns True if key was new (not processed), False if duplicate.
        """
        if self.redis:
            # Atomic check-and-set
            result = self.redis.set(key, '1', nx=True, ex=self.ttl)
            return result is not None
        else:
            if key in self._memory_store:
                return False
            self._memory_store.add(key)
            return True

    def exists(self, key: str) -> bool:
        if self.redis:
            return self.redis.exists(key) > 0
        return key in self._memory_store

    def delete(self, key: str) -> bool:
        if self.redis:
            return self.redis.delete(key) > 0
        self._memory_store.discard(key)
        return True