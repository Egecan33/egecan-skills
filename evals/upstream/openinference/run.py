"""Emit a synthetic OpenInference trace through the OpenTelemetry SDK, then diagnose the export.

In-memory exporter only: nothing leaves the process. Prints one JSON document.
"""
import json
import sys
from datetime import datetime
from importlib.metadata import version

from opentelemetry import trace as otel
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode

from openinference.instrumentation import REDACTED_VALUE, TraceConfig, TracerProvider
from openinference.semconv.trace import OpenInferenceSpanKindValues as Kind
from openinference.semconv.trace import SpanAttributes as Attr

BASE_NS = 1_800_000_000 * 10**9  # fixed synthetic epoch so the run is repeatable
MS = 10**6
SECRET = "synthetic question text"

# name, kind, start_ms, end_ms, status, exception, extra attributes
PLAN = [
    ("retrieve", Kind.RETRIEVER, 10, 30, StatusCode.ERROR, TimeoutError("index timeout"), {"retry.attempt": 1}),
    ("retrieve", Kind.RETRIEVER, 35, 70, StatusCode.OK, None, {"retry.attempt": 2}),
    ("model", Kind.LLM, 50, 90, None, None, {Attr.INPUT_VALUE: SECRET, "app.query": SECRET}),
    ("write_note", Kind.TOOL, 92, 98, StatusCode.ERROR, RuntimeError("tool rejected input"), {}),
]


def emit(config):
    exporter = InMemorySpanExporter()
    provider = TracerProvider(config=config)
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("upstream-smoke")
    root = tracer.start_span("agent", start_time=BASE_NS,
                             attributes={Attr.OPENINFERENCE_SPAN_KIND: Kind.AGENT.value})
    parent = otel.set_span_in_context(root)
    for name, kind, start, end, status, error, extra in PLAN:
        span = tracer.start_span(name, context=parent, start_time=BASE_NS + start * MS,
                                 attributes={Attr.OPENINFERENCE_SPAN_KIND: kind.value, **extra})
        if error is not None:
            span.record_exception(error, timestamp=BASE_NS + end * MS)
        if status is not None:
            span.set_status(Status(status))
        span.end(end_time=BASE_NS + end * MS)
    root.set_status(Status(StatusCode.ERROR, "tool step failed"))
    root.end(end_time=BASE_NS + 100 * MS)
    return [json.loads(span.to_json()) for span in exporter.get_finished_spans()]


def parse_ms(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000


def union_ms(intervals):
    total, cursor = 0.0, None
    for start, end in sorted(intervals):
        if cursor is None or start > cursor:
            total += end - start
            cursor = end
        elif end > cursor:
            total += end - cursor
            cursor = end
    return total


def diagnose(spans):
    ids = [s["context"]["span_id"] for s in spans]
    by_id = {s["context"]["span_id"]: s for s in spans}
    roots = [s for s in spans if s["parent_id"] is None]
    root = roots[0]
    t0 = parse_ms(root["start_time"])
    rows = []
    for s in spans:
        rows.append({
            "name": s["name"],
            "oi_kind": s["attributes"].get(Attr.OPENINFERENCE_SPAN_KIND),
            "otel_kind": s["kind"],
            "start_ms": round(parse_ms(s["start_time"]) - t0, 3),
            "end_ms": round(parse_ms(s["end_time"]) - t0, 3),
            "status": s["status"]["status_code"],
            "exception_events": [e["attributes"].get("exception.type")
                                 for e in s["events"] if e["name"] == "exception"],
            "attempt": s["attributes"].get("retry.attempt"),
        })
    rows.sort(key=lambda r: (r["start_ms"], r["end_ms"]))
    children = [r for r in rows if r["name"] != root["name"]]
    intervals = [(r["start_ms"], r["end_ms"]) for r in children]
    wall = round(parse_ms(root["end_time"]) - t0, 3)
    covered = round(union_ms(intervals), 3)
    # Order by when the error became known (span end), not by span start:
    # an enclosing span starts first but receives its status last.
    errors = sorted((r for r in rows if r["status"] == "ERROR"), key=lambda r: r["end_ms"])
    retries = {}
    for r in children:
        retries.setdefault(r["name"], []).append(r["status"])
    recovered = [name for name, statuses in retries.items()
                 if len(statuses) > 1 and statuses[0] == "ERROR" and statuses[-1] == "OK"]
    label = lambda r: f'{r["name"]}#{r["attempt"]}' if r["attempt"] else r["name"]  # noqa: E731
    return {
        "validation": {
            "span_count": len(spans),
            "trace_ids": sorted({s["context"]["trace_id"] for s in spans}),
            "duplicate_span_ids": len(ids) != len(set(ids)),
            "root_count": len(roots),
            "orphan_parents": [s["name"] for s in spans
                               if s["parent_id"] is not None and s["parent_id"] not in by_id],
            "children_inside_root": all(0 <= a <= b <= wall for a, b in intervals),
            "raw_timestamp_example": root["start_time"],
        },
        "timeline": rows,
        "timing": {
            "root_wall_ms": wall,
            "children_union_ms": covered,
            "children_inclusive_sum_ms": round(sum(b - a for a, b in intervals), 3),
            "uncovered_ms": round(wall - covered, 3),
        },
        "errors": {
            "error_spans_by_end_time": [label(r) for r in errors],
            "error_spans_by_start_time": [label(r) for r in rows if r["status"] == "ERROR"],
            "earliest_error": label(errors[0]) if errors else None,
            "earliest_unrecovered_child_error": next(
                (label(r) for r in errors if r in children and r["name"] not in recovered), None),
            "recovered_by_retry": recovered,
            "unset_status_spans": [r["name"] for r in rows if r["status"] == "UNSET"],
        },
    }


def masking(spans):
    model = next(s for s in spans if s["name"] == "model")
    return {"input.value": model["attributes"].get(Attr.INPUT_VALUE),
            "app.query": model["attributes"].get("app.query")}


def main():
    default_spans = emit(TraceConfig())
    hidden_spans = emit(TraceConfig(hide_inputs=True))
    report = {
        "versions": {name: version(name) for name in (
            "openinference-semantic-conventions", "openinference-instrumentation", "opentelemetry-sdk")},
        "diagnosis": diagnose(default_spans),
        "masking": {
            "default_config": masking(default_spans),
            "hide_inputs": masking(hidden_spans),
            "redacted_marker": REDACTED_VALUE,
        },
    }
    d = report["diagnosis"]
    report["checks"] = {
        "overlap_detected": d["timing"]["children_inclusive_sum_ms"] > d["timing"]["children_union_ms"],
        "wall_union_uncovered": [d["timing"]["root_wall_ms"], d["timing"]["children_union_ms"],
                                 d["timing"]["uncovered_ms"]] == [100.0, 81.0, 19.0],
        "error_and_retry_found": d["errors"]["recovered_by_retry"] == ["retrieve"]
                                 and d["errors"]["error_spans_by_end_time"] == ["retrieve#1", "write_note", "agent"],
        "start_order_would_blame_root": d["errors"]["error_spans_by_start_time"][0] == "agent"
                                        and d["errors"]["earliest_unrecovered_child_error"] == "write_note",
        "hide_inputs_redacts_semconv_key": report["masking"]["hide_inputs"]["input.value"] == REDACTED_VALUE,
        "custom_key_left_unmasked": report["masking"]["hide_inputs"]["app.query"] == SECRET,
    }
    print(json.dumps(report, indent=2))
    return 0 if all(report["checks"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
