import json
import logging
import os
from datetime import UTC, datetime
from functools import cache
from time import perf_counter

from fastapi import Request
from fastapi.responses import Response
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import SpanKind, Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

log = logging.getLogger("forma")
propagation = TraceContextTextMapPropagator()
tracer = trace.get_tracer(__name__)
methods = frozenset({"GET", "HEAD", "OPTIONS", "POST", "PUT", "DELETE", "PATCH"})
excluded = frozenset({"/metrics", "/live", "/ready"})
requests = Counter("forma_http_requests", "HTTP requests", ("method", "route", "status"))
duration = Histogram(
    "forma_http_request_duration_seconds", "HTTP duration", ("method", "route"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10),
)


class JsonLogFormatter(logging.Formatter):
    def format(self, record):
        body = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "severity": record.levelname,
            "service": os.getenv("SERVICE", "forma"),
            "event": record.getMessage(),
        }
        for field in ("http_method", "http_route", "http_status", "duration_ms", "error_type", "event_type"):
            if hasattr(record, field):
                body[field] = getattr(record, field)
        context = trace.get_current_span().get_span_context()
        if context.is_valid:
            body["trace_id"] = f"{context.trace_id:032x}"
        return json.dumps(body, ensure_ascii=False)


@cache
def configure(service: str):
    resource = Resource.create({"service.name": service, "service.namespace": "forma"})
    log.setLevel(logging.INFO)
    log.propagate = False
    console = logging.StreamHandler()
    console.setFormatter(JsonLogFormatter())
    log.addHandler(console)

    if endpoint := os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
        traces = TracerProvider(resource=resource)
        traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=3)))
        trace.set_tracer_provider(traces)
    if endpoint := os.getenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT"):
        logs = LoggerProvider(resource=resource)
        logs.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(endpoint=endpoint, timeout=3)))
        log.addHandler(LoggingHandler(level=logging.INFO, logger_provider=logs))


def install(app, service: str):
    configure(service)

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.middleware("http")
    async def observe(request: Request, call_next):
        if request.scope["path"] in excluded:
            return await call_next(request)
        method = request.method if request.method in methods else "OTHER"
        started = perf_counter()
        parent = propagation.extract(dict(request.headers))
        with tracer.start_as_current_span(method, context=parent, kind=SpanKind.SERVER,
                                          record_exception=False, set_status_on_exception=False) as span:
            status, error_type = 500, None
            try:
                response = await call_next(request)
                status = response.status_code
                context = span.get_span_context()
                if context.is_valid:
                    response.headers["X-Trace-Id"] = f"{context.trace_id:032x}"
                return response
            except Exception as exc:
                error_type = type(exc).__name__
                raise
            finally:
                route = getattr(request.scope.get("route"), "path", "unmatched")
                elapsed = perf_counter() - started
                requests.labels(method, route, status).inc()
                duration.labels(method, route).observe(elapsed)
                span.update_name(f"{method} {route}")
                span.set_attributes({
                    "http.request.method": method,
                    "http.route": route,
                    "http.response.status_code": status,
                })
                if status >= 500:
                    span.set_status(Status(StatusCode.ERROR))
                log.log(logging.ERROR if status >= 500 else logging.INFO, "http.request", extra={
                    "http_method": method, "http_route": route, "http_status": status,
                    "duration_ms": round(elapsed * 1000, 2), "error_type": error_type or "",
                })
