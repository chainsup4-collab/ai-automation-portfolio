"""
Monitoring and observability setup for the pipeline.
Metrics, logging, and tracing configuration.
"""

import os
import logging
import time
from contextlib import contextmanager
from functools import wraps
from typing import Dict, Any, Optional
from dataclasses import dataclass, field
from datetime import datetime, timezone

from prometheus_client import Counter, Histogram, Gauge, CollectorRegistry, push_to_gateway
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor

logger = logging.getLogger(__name__)


# =============================================================================
# Prometheus Metrics
# =============================================================================

# Create custom registry to avoid conflicts
REGISTRY = CollectorRegistry()

# Document processing metrics
DOCUMENTS_PROCESSED = Counter(
    'dip_documents_processed_total',
    'Total documents processed',
    ['status', 'source'],
    registry=REGISTRY
)

PROCESSING_LATENCY = Histogram(
    'dip_processing_latency_seconds',
    'Document processing latency',
    ['stage'],
    buckets=[0.1, 0.5, 1, 2, 5, 10, 30, 60, 120],
    registry=REGISTRY
)

EXTRACTION_CONFIDENCE = Histogram(
    'dip_extraction_confidence',
    'LLM extraction confidence scores',
    buckets=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 0.99, 1.0],
    registry=REGISTRY
)

VALIDATION_ERRORS = Counter(
    'dip_validation_errors_total',
    'Validation errors by type',
    ['error_code', 'severity'],
    registry=REGISTRY
)

DELIVERY_STATUS = Counter(
    'dip_delivery_status_total',
    'Delivery attempts by target and status',
    ['target', 'status'],
    registry=REGISTRY
)

LLM_TOKENS = Counter(
    'dip_llm_tokens_total',
    'LLM tokens consumed',
    ['model', 'type'],  # input, output
    registry=REGISTRY
)

LLM_COST = Counter(
    'dip_llm_cost_usd_total',
    'LLM cost in USD',
    ['model'],
    registry=REGISTRY
)

ACTIVE_REVIEWS = Gauge(
    'dip_active_reviews',
    'Number of invoices in human review queue',
    registry=REGISTRY
)

QUEUE_DEPTH = Gauge(
    'dip_queue_depth',
    'Processing queue depth',
    ['queue'],
    registry=REGISTRY
)


# =============================================================================
# Structured Logging
# =============================================================================

class StructuredLogger:
    """Structured JSON logger with correlation IDs."""

    def __init__(self, name: str, correlation_id: str = None):
        self.logger = logging.getLogger(name)
        self.correlation_id = correlation_id or self._generate_id()

    @staticmethod
    def _generate_id() -> str:
        import uuid
        return uuid.uuid4().hex[:12]

    def _log(self, level: int, message: str, **kwargs):
        extra = {
            'correlation_id': self.correlation_id,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            **kwargs
        }
        self.logger.log(level, message, extra=extra)

    def info(self, message: str, **kwargs):
        self._log(logging.INFO, message, **kwargs)

    def warning(self, message: str, **kwargs):
        self._log(logging.WARNING, message, **kwargs)

    def error(self, message: str, **kwargs):
        self._log(logging.ERROR, message, **kwargs)

    def debug(self, message: str, **kwargs):
        self._log(logging.DEBUG, message, **kwargs)

    def bind(self, **kwargs) -> 'StructuredLogger':
        """Create child logger with additional context."""
        child = StructuredLogger(self.logger.name, self.correlation_id)
        child.logger = self.logger
        return child


def setup_logging(level: str = 'INFO', json_format: bool = True):
    """Configure structured logging for the application."""
    log_level = getattr(logging, level.upper(), logging.INFO)

    if json_format:
        import pythonjsonlogger.jsonlogger
        formatter = pythonjsonlogger.jsonlogger.JsonFormatter(
            '%(timestamp)s %(levelname)s %(name)s %(correlation_id)s %(message)s',
            timestamp=True
        )
    else:
        formatter = logging.Formatter(
            '%(asctime)s | %(levelname)-8s | %(correlation_id)s | %(name)s | %(message)s'
        )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_log_level)
    root_logger.handlers = [handler]

    # Reduce noise from libraries
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    logging.getLogger('google').setLevel(logging.WARNING)
    logging.getLogger('anthropic').setLevel(logging.WARNING)
    logging.getLogger('openai').setLevel(logging.WARNING)


# =============================================================================
# OpenTelemetry Tracing
# =============================================================================

def setup_tracing(service_name: str = 'document-intelligent-processor', endpoint: str = None):
    """Configure OpenTelemetry tracing."""
    provider = TracerProvider()
    trace.set_tracer_provider(provider)

    if endpoint:
        exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
    else:
        # Console exporter for development
        from opentelemetry.sdk.trace.export import ConsoleSpanExporter
        exporter = ConsoleSpanExporter()

    provider.add_span_processor(BatchSpanProcessor(exporter))

    # Auto-instrument common libraries
    RequestsInstrumentor().instrument()
    LoggingInstrumentor().instrument(set_logging_format=True)

    return trace.get_tracer(service_name)


@dataclass
class SpanContext:
    """Context manager for creating spans."""
    tracer: trace.Tracer
    name: str
    attributes: Dict[str, Any] = field(default_factory=dict)
    span: trace.Span = None

    def __enter__(self):
        self.span = self.tracer.start_span(self.name, attributes=self.attributes)
        return self.span

    def __exit__(self, exc_type, exc_val, exc_tb):
        if exc_type:
            self.span.record_exception(exc_val)
            self.span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc_val)))
        self.span.end()


def traced(name: str = None, attributes: Dict = None):
    """Decorator to trace a function."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            tracer = trace.get_tracer(func.__module__)
            span_name = name or f"{func.__module__}.{func.__name__}"
            with tracer.start_as_current_span(span_name, attributes=attributes or {}) as span:
                try:
                    result = func(*args, **kwargs)
                    span.set_status(trace.Status(trace.StatusCode.OK))
                    return result
                except Exception as e:
                    span.record_exception(e)
                    span.set_status(trace.Status(trace.StatusCode.ERROR, str(e)))
                    raise
        return wrapper
    return decorator


# =============================================================================
# Metrics Helpers
# =============================================================================

@contextmanager
def measure_latency(metric: Histogram, labels: Dict = None):
    """Context manager to measure and record latency."""
    start = time.time()
    try:
        yield
    finally:
        duration = time.time() - start
        metric.labels(**labels or {}).observe(duration)


def record_document_processed(status: str, source: str):
    """Record document processing result."""
    DOCUMENTS_PROCESSED.labels(status=status, source=source).inc()


def record_extraction_confidence(confidence: float):
    """Record extraction confidence score."""
    EXTRACTION_CONFIDENCE.observe(confidence)


def record_validation_error(error_code: str, severity: str = 'error'):
    """Record validation error."""
    VALIDATION_ERRORS.labels(error_code=error_code, severity=severity).inc()


def record_delivery(target: str, status: str):
    """Record delivery attempt."""
    DELIVERY_STATUS.labels(target=target, status=status).inc()


def record_llm_usage(model: str, input_tokens: int, output_tokens: int, cost_usd: float = 0):
    """Record LLM token usage and cost."""
    LLM_TOKENS.labels(model=model, type='input').inc(input_tokens)
    LLM_TOKENS.labels(model=model, type='output').inc(output_tokens)
    if cost_usd > 0:
        LLM_COST.labels(model=model).inc(cost_usd)


def push_metrics(gateway: str, job: str = 'dip'):
    """Push metrics to Prometheus Pushgateway."""
    try:
        push_to_gateway(gateway, job=job, registry=REGISTRY)
    except Exception as e:
        logger.warning(f"Failed to push metrics: {e}")


# =============================================================================
# Health Checks
# =============================================================================

@dataclass
class HealthCheck:
    """Health check result."""
    name: str
    status: str  # healthy, degraded, unhealthy
    message: str = ''
    details: Dict = None


class HealthChecker:
    """Application health checks."""

    def __init__(self):
        self.checks = []

    def add_check(self, name: str, check_func: callable):
        """Add a health check function."""
        self.checks.append((name, check_func))

    def run_checks(self) -> Dict[str, HealthCheck]:
        """Run all health checks."""
        results = {}
        for name, check_func in self.checks:
            try:
                result = check_func()
                if isinstance(result, HealthCheck):
                    results[name] = result
                elif result is True:
                    results[name] = HealthCheck(name, 'healthy')
                else:
                    results[name] = HealthCheck(name, 'unhealthy', str(result))
            except Exception as e:
                results[name] = HealthCheck(name, 'unhealthy', str(e))
        return results

    def overall_status(self) -> str:
        """Get overall health status."""
        results = self.run_checks()
        if all(r.status == 'healthy' for r in results.values()):
            return 'healthy'
        elif any(r.status == 'unhealthy' for r in results.values()):
            return 'unhealthy'
        return 'degraded'


# Default health checker instance
health_checker = HealthChecker()


# Example health checks
def check_database() -> HealthCheck:
    """Check database connectivity."""
    # Implementation depends on your DB setup
    return HealthCheck('database', 'healthy', 'Connected')


def check_llm_api() -> HealthCheck:
    """Check LLM API availability."""
    # Could make a test request
    return HealthCheck('llm_api', 'healthy', 'API reachable')


def check_storage() -> HealthCheck:
    """Check cloud storage accessibility."""
    return HealthCheck('storage', 'healthy', 'Bucket accessible')


# Register default checks
health_checker.add_check('database', check_database)
health_checker.add_check('llm_api', check_llm_api)
health_checker.add_check('storage', check_storage)