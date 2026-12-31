"""OpenTelemetry export of agent spans and security metrics.

Enabled with ``LII_OTEL_ENABLED=true`` plus the standard ``OTEL_EXPORTER_OTLP_ENDPOINT`` /
``OTEL_SERVICE_NAME`` variables. Without the SDK installed this module is a no-op.
"""

from __future__ import annotations

import logging
from typing import Any

from ..models import AgentTrace, Finding

log = logging.getLogger(__name__)


class OtelExporter:
    def __init__(self) -> None:
        self.enabled = False
        try:
            from opentelemetry import metrics, trace
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
        except ImportError:
            log.info("OpenTelemetry SDK not installed; OTel export disabled")
            return
        resource = Resource.create({"service.name": "lii-backend", "service.namespace": "leo-investment-intelligence"})
        provider = TracerProvider(resource=resource)
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
        metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[PeriodicExportingMetricReader(OTLPMetricExporter())]))
        self.tracer = trace.get_tracer("lii")
        meter = metrics.get_meter("lii")
        self.findings_counter = meter.create_counter("lii.security.findings", description="Security findings by category and severity")
        self.traces_counter = meter.create_counter("lii.agent.traces", description="Agent traces evaluated")
        self.enabled = True

    def export(self, trace: AgentTrace, findings: list[Finding]) -> None:
        if not self.enabled:
            return
        attrs: dict[str, Any] = {"lii.session_id": trace.session_id, "lii.trace_id": trace.trace_id,
                                 "lii.company_id": trace.company_id or "", "lii.source": trace.source}
        with self.tracer.start_as_current_span(trace.agent_name, attributes=attrs) as root:
            for s in trace.spans[1:]:
                with self.tracer.start_as_current_span(s.name, attributes={"lii.span_type": s.span_type.value,
                                                                           "lii.denied": bool(s.attributes.get("denied"))}):
                    pass
            root.set_attribute("lii.findings", len(findings))
        self.traces_counter.add(1, {"source": trace.source})
        for f in findings:
            self.findings_counter.add(1, {"category": f.category.value, "severity": f.severity.value})
