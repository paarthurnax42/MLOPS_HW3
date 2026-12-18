"""Опциональный OTel-экспорт. Основные трассы — JSONL в traces/.

OTEL_ENABLED=1 + профиль traces (Jaeger) включает экспорт спанов.
Без флага (или без пакета opentelemetry) используется no-op трейсер,
приложение работает идентично.
"""
import os
from contextlib import contextmanager


class _NoopSpan:
    def set_attribute(self, *a, **k):
        pass


class _NoopTracer:
    @contextmanager
    def start_as_current_span(self, name, attributes=None):
        yield _NoopSpan()


def setup():
    if not os.environ.get("OTEL_ENABLED"):
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    except ImportError:
        print("OTEL_ENABLED=1, но opentelemetry не установлен — остаются только JSONL-трассы")
        return False
    trace.set_tracer_provider(TracerProvider())
    trace.get_tracer_provider().add_span_processor(BatchSpanProcessor(
        OTLPSpanExporter(endpoint=os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "http://jaeger:4317"),
                         insecure=True)))
    return True


def get_tracer(name):
    if os.environ.get("OTEL_ENABLED"):
        try:
            from opentelemetry import trace
            return trace.get_tracer(name)
        except ImportError:
            pass
    return _NoopTracer()
