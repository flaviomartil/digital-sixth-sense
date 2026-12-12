"""Neurosymbolic Signal Soup, Pattern Whisperer, ADWIN Drift & Mamdani Fuzzy Court."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from .models import (
    AlignedBucket,
    BaselineProfile,
    DetectorReading,
    FuzzyEvaluation,
    IncidentVerdict,
    MuteRule,
    ReplaySummary,
    TelemetryEvent,
)
from .policy import validate_telemetry_record
from .prometheus import prometheus_records

DEFAULT_STATIC_THRESHOLDS: dict[str, float] = {
    "retry_count": 6.0,
    "queue_lag_ms": 500.0,
    "memory_mb": 900.0,
    "latency_ms": 450.0,
    "schema_warnings": 10.0,
    "error_rate": 0.15,
}


def generate_demo_telemetry(seed: int = 42, buckets: int = 36) -> list[TelemetryEvent]:
    """Generate a deterministic multi-service telemetry fixture.

    Demonstrates:
    1. 'checkout-pipeline': subtle queue creep + retry jitter + memory slope across
       three linked services where static thresholds stay silent, yet fuzzy fusion
       catches the emerging incident early.
    2. 'echo-cluster': four correlated replica pods echoing one minor latency hiccup;
       duplicate discounting prevents 4x fake independent votes.
    3. 'billing-sync': intentional missing telemetry gaps flagged as MISSING_TELEMETRY.
    """
    rng = random.Random(seed)
    base_ts = 1770000000.0
    step = 60.0
    events: list[TelemetryEvent] = []

    for i in range(buckets):
        ts = base_ts + i * step
        onset = max(0, i - 14)

        # 1. checkout-pipeline: three distinct services with subtle coupled creep
        # Static thresholds (6.0, 500.0, 900.0) are NEVER breached.
        retry_val = 1.0 + 0.06 * onset + rng.gauss(0.0, 0.14)
        if i >= 16:
            retry_val += 0.22 * math.sin(i * 0.9)  # subtle retry jitter
        events.append(
            TelemetryEvent(
                timestamp=ts,
                service="api-gateway",
                metric="retry_count",
                value=round(max(0.1, retry_val), 3),
                sensor_id="gw-main",
                hyperedge="checkout-pipeline",
                correlation_group="",
            )
        )

        lag_val = 118.0 + 4.2 * onset + rng.gauss(0.0, 8.5)
        events.append(
            TelemetryEvent(
                timestamp=ts,
                service="queue-worker",
                metric="queue_lag_ms",
                value=round(max(10.0, lag_val), 3),
                sensor_id="qw-main",
                hyperedge="checkout-pipeline",
                correlation_group="",
            )
        )

        mem_val = 512.0 + 2.4 * onset + rng.gauss(0.0, 4.5)
        events.append(
            TelemetryEvent(
                timestamp=ts,
                service="cache-node",
                metric="memory_mb",
                value=round(max(128.0, mem_val), 3),
                sensor_id="cache-01",
                hyperedge="checkout-pipeline",
                correlation_group="",
            )
        )

        # 2. echo-cluster: 4 correlated replica pods echoing one minor shared hiccup
        shared_wave = 140.0 + (12.0 if 18 <= i <= 24 else 0.0) + rng.gauss(0.0, 3.0)
        for pod_idx in range(1, 5):
            pod_val = shared_wave + rng.gauss(0.0, 0.25)
            events.append(
                TelemetryEvent(
                    timestamp=ts,
                    service="edge-proxy",
                    metric="latency_ms",
                    value=round(max(20.0, pod_val), 3),
                    sensor_id=f"pod-replica-{pod_idx}",
                    hyperedge="echo-cluster",
                    correlation_group="redis-echo",
                )
            )

        # 3. billing-sync: intentional telemetry gaps (missing buckets 12..19)
        if not (12 <= i <= 19):
            warn_val = 1.0 + (0.4 if i >= 22 else 0.0) + rng.gauss(0.0, 0.15)
            events.append(
                TelemetryEvent(
                    timestamp=ts,
                    service="billing-sync",
                    metric="schema_warnings",
                    value=round(max(0.0, warn_val), 3),
                    sensor_id="bill-01",
                    hyperedge="billing-mesh",
                    correlation_group="",
                )
            )

    return events


def load_telemetry_file(path: str | Path) -> list[TelemetryEvent]:
    """Load and validate authorized software telemetry from JSON, JSONL, CSV, or OTLP JSONL.

    OTLP JSONL files (one ``ExportMetricsServiceRequest`` / ``ExportTraceServiceRequest``
    per line) are detected by their ``resourceMetrics`` / ``resourceSpans`` structure and
    parsed into :class:`TelemetryEvent` instances via :func:`_load_otlp_jsonl`.
    """
    p = Path(path)
    raw_records: list[dict[str, Any]] = []
    suffix = p.suffix.lower()
    text = p.read_text(encoding="utf-8")

    if suffix == ".prom":
        raw_records.extend(prometheus_records(p))
    elif suffix == ".jsonl":
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if lines and _looks_like_otlp_line(lines[0]):
            return _load_otlp_jsonl(text)
        raw_records = [json.loads(line) for line in lines]
    elif suffix == ".csv":
        reader = csv.DictReader(text.splitlines())
        raw_records = [dict(row) for row in reader]
    else:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and "events" in parsed:
            raw_records = list(parsed["events"])
        elif isinstance(parsed, list):
            raw_records = list(parsed)
        else:
            raise ValueError("JSON telemetry must be a list of events or {'events': [...]}.")

    events: list[TelemetryEvent] = []
    for rec in raw_records:
        validate_telemetry_record(rec)
        events.append(
            TelemetryEvent(
                timestamp=float(rec["timestamp"]),
                service=str(rec["service"]),
                metric=str(rec["metric"]),
                value=float(rec["value"]),
                sensor_id=str(rec.get("sensor_id", "default")),
                hyperedge=str(rec.get("hyperedge", "core-pipeline")),
                correlation_group=str(rec.get("correlation_group", "")),
                metadata=dict(rec.get("metadata", {}))
                if isinstance(rec.get("metadata"), dict)
                else {},
            )
        )
    events.sort(key=lambda e: e.timestamp)
    return events


def _looks_like_otlp_line(line: str) -> bool:
    """Return True if a JSONL line is an OTLP export request envelope."""
    try:
        obj = json.loads(line)
    except json.JSONDecodeError:
        return False
    return isinstance(obj, dict) and (
        isinstance(obj.get("resourceMetrics"), list)
        or isinstance(obj.get("resourceSpans"), list)
    )


def _load_otlp_jsonl(text: str) -> list[TelemetryEvent]:
    """Parse OTLP JSONL export requests into validated TelemetryEvent instances."""
    events: list[TelemetryEvent] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        if not isinstance(obj, dict):
            continue
        if isinstance(obj.get("resourceMetrics"), list):
            events.extend(_otlp_resource_metrics_to_events(obj["resourceMetrics"]))
        elif isinstance(obj.get("resourceSpans"), list):
            events.extend(_otlp_resource_spans_to_events(obj["resourceSpans"]))
    for event in events:
        validate_telemetry_record(event.to_dict())
    events.sort(key=lambda e: e.timestamp)
    return events


def _otlp_any_value(value: Any) -> Any:
    """Convert an OTLP AnyValue (proto3 JSON mapping) to a native Python value."""
    if isinstance(value, dict):
        if "stringValue" in value:
            return value["stringValue"]
        if "boolValue" in value:
            return value["boolValue"]
        if "intValue" in value:
            try:
                return int(value["intValue"])
            except (TypeError, ValueError):
                return value["intValue"]
        if "doubleValue" in value:
            try:
                return float(value["doubleValue"])
            except (TypeError, ValueError):
                return value["doubleValue"]
        if "arrayValue" in value:
            return [
                _otlp_any_value(item)
                for item in value.get("arrayValue", {}).get("values", [])
            ]
        if "kvlistValue" in value:
            return {
                str(item.get("key", "")): _otlp_any_value(item.get("value"))
                for item in value.get("kvlistValue", {}).get("values", [])
            }
    return value


def _otlp_attribute_value(attr: Any) -> Any:
    """Convert a single OTLP KeyValue attribute to a native (key, value) pair."""
    if isinstance(attr, dict):
        key = str(attr.get("key", ""))
        return key, _otlp_any_value(attr.get("value"))
    return "", None


def _otlp_resource_metadata(resource: Any) -> tuple[str, dict[str, Any]]:
    """Extract service.name and remaining attributes from an OTLP Resource."""
    service = "otel-collector"
    metadata: dict[str, Any] = {}
    if isinstance(resource, dict):
        for attr in resource.get("attributes", []):
            key, val = _otlp_attribute_value(attr)
            if not key:
                continue
            if key == "service.name":
                service = str(val) if val is not None else service
            else:
                metadata[key] = val
    return service, metadata


def _otlp_scope_metadata(scope: Any) -> dict[str, Any]:
    """Extract scope name/version from an OTLP InstrumentationScope."""
    metadata: dict[str, Any] = {}
    if isinstance(scope, dict):
        name = scope.get("name")
        if name is not None:
            metadata["scope_name"] = str(name)
        version = scope.get("version")
        if version is not None:
            metadata["scope_version"] = str(version)
    return metadata


def _otlp_datapoint_metadata(dp: Any) -> dict[str, Any]:
    """Extract data point attributes into metadata."""
    metadata: dict[str, Any] = {}
    if isinstance(dp, dict):
        for attr in dp.get("attributes", []):
            key, val = _otlp_attribute_value(attr)
            if key:
                metadata[key] = val
    return metadata


def _otlp_to_float(value: Any) -> float | None:
    """Best-effort conversion of an OTLP numeric value to float."""
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    if isinstance(value, dict):
        for key in ("asDouble", "asInt", "doubleValue", "intValue", "value"):
            if key in value:
                return _otlp_to_float(value[key])
    return None


def _otlp_datapoint_value(dp: Any) -> float | None:
    """Extract the scalar value from an OTLP data point."""
    if not isinstance(dp, dict):
        return None
    val = dp.get("value")
    if val is not None:
        return _otlp_to_float(val)
    for key in ("asDouble", "asInt", "doubleValue", "intValue"):
        if key in dp:
            return _otlp_to_float(dp[key])
    return None


def _otlp_datapoint_time_seconds(dp: Any) -> float:
    """Extract the record timestamp (seconds) from an OTLP data point."""
    if not isinstance(dp, dict):
        return 0.0
    for key in ("timeUnixNano", "time_unix_nano"):
        raw = dp.get(key)
        if raw is not None:
            try:
                nanos = int(raw) if isinstance(raw, str) else int(float(raw))
                return nanos / 1_000_000_000.0
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def _otlp_metric_data_points(metric: Any) -> list[dict[str, Any]]:
    """Return the data points for a single OTLP Metric, regardless of data type."""
    if not isinstance(metric, dict):
        return []
    for key in (
        "gauge",
        "sum",
        "histogram",
        "exponentialHistogram",
        "exponential_histogram",
        "summary",
    ):
        data = metric.get(key)
        if isinstance(data, dict):
            points = data.get("dataPoints")
            if isinstance(points, list):
                return points
    return []


def _otlp_resource_metrics_to_events(resource_metrics: list[Any]) -> list[TelemetryEvent]:
    """Convert a list of OTLP ResourceMetrics into TelemetryEvent instances."""
    events: list[TelemetryEvent] = []
    for rm in resource_metrics:
        if not isinstance(rm, dict):
            continue
        service, base_metadata = _otlp_resource_metadata(rm.get("resource"))
        for sm in rm.get("scopeMetrics", []):
            if not isinstance(sm, dict):
                continue
            scope_metadata = _otlp_scope_metadata(sm.get("scope"))
            for metric in sm.get("metrics", []):
                if not isinstance(metric, dict):
                    continue
                metric_name = str(metric.get("name") or "otlp-metric")
                unit = metric.get("unit")
                if unit is not None:
                    base_metadata["unit"] = str(unit)
                for dp in _otlp_metric_data_points(metric):
                    value = _otlp_datapoint_value(dp)
                    if value is None:
                        continue
                    metadata = dict(base_metadata)
                    metadata.update(scope_metadata)
                    metadata.update(_otlp_datapoint_metadata(dp))
                    events.append(
                        TelemetryEvent(
                            timestamp=_otlp_datapoint_time_seconds(dp),
                            service=service,
                            metric=metric_name,
                            value=value,
                            sensor_id=str(scope_metadata.get("scope_name", "default")),
                            hyperedge="core-pipeline",
                            correlation_group="",
                            metadata=metadata,
                        )
                    )
    return events


def _otlp_resource_spans_to_events(resource_spans: list[Any]) -> list[TelemetryEvent]:
    """Convert a list of OTLP ResourceSpans into TelemetryEvent instances (span duration)."""
    events: list[TelemetryEvent] = []
    for rs in resource_spans:
        if not isinstance(rs, dict):
            continue
        service, base_metadata = _otlp_resource_metadata(rs.get("resource"))
        for ss in rs.get("scopeSpans", []):
            if not isinstance(ss, dict):
                continue
            scope_metadata = _otlp_scope_metadata(ss.get("scope"))
            for span in ss.get("spans", []):
                if not isinstance(span, dict):
                    continue
                span_name = str(span.get("name") or "otlp-span")
                start_ts = _otlp_span_time_seconds(span, "startTimeUnixNano")
                end_ts = _otlp_span_time_seconds(span, "endTimeUnixNano")
                value = end_ts - start_ts if end_ts and start_ts else 0.0
                metadata = dict(base_metadata)
                metadata.update(scope_metadata)
                metadata.update(_otlp_datapoint_metadata(span))
                metadata["span_name"] = span_name
                metadata["span_kind"] = str(span.get("kind", "SPAN_KIND_UNSPECIFIED"))
                status = span.get("status")
                if isinstance(status, dict):
                    metadata["status_code"] = str(status.get("code", "STATUS_CODE_UNSET"))
                events.append(
                    TelemetryEvent(
                        timestamp=start_ts or 0.0,
                        service=service,
                        metric=f"span:{span_name}",
                        value=round(value * 1000.0, 4),
                        sensor_id=str(scope_metadata.get("scope_name", "default")),
                        hyperedge="core-pipeline",
                        correlation_group="",
                        metadata=metadata,
                    )
                )
    return events


def _otlp_span_time_seconds(span: Any, key: str) -> float:
    """Extract a span timestamp (seconds) from an OTLP Span."""
    if not isinstance(span, dict):
        return 0.0
    raw = span.get(key)
    if raw is None:
        return 0.0
    try:
        nanos = int(raw) if isinstance(raw, str) else int(float(raw))
        return nanos / 1_000_000_000.0
    except (TypeError, ValueError):
        return 0.0


def align_telemetry_streams(
    events: list[TelemetryEvent], bucket_seconds: float = 60.0
) -> list[AlignedBucket]:
    """Align irregular timestamps onto a uniform bucket grid; mark gaps as MISSING_TELEMETRY."""
    if not events:
        return []
    min_ts = min(e.timestamp for e in events)
    max_ts = max(e.timestamp for e in events)
    num_buckets = max(1, int(math.floor((max_ts - min_ts) / bucket_seconds)) + 1)

    grouped: dict[tuple[str, str, str, str, str], dict[int, list[float]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for ev in events:
        idx = int(math.floor((ev.timestamp - min_ts) / bucket_seconds))
        key = (ev.service, ev.metric, ev.sensor_id, ev.hyperedge, ev.correlation_group)
        grouped[key][idx].append(ev.value)

    aligned: list[AlignedBucket] = []
    for key in sorted(grouped.keys()):
        service, metric, sensor_id, hyperedge, corr_group = key
        bucket_map = grouped[key]
        for idx in range(num_buckets):
            ts = min_ts + idx * bucket_seconds
            vals = bucket_map.get(idx)
            if vals:
                aligned.append(
                    AlignedBucket(
                        bucket_index=idx,
                        timestamp=ts,
                        service=service,
                        metric=metric,
                        sensor_id=sensor_id,
                        hyperedge=hyperedge,
                        correlation_group=corr_group,
                        value=statistics.fmean(vals),
                        status="OK",
                    )
                )
            else:
                aligned.append(
                    AlignedBucket(
                        bucket_index=idx,
                        timestamp=ts,
                        service=service,
                        metric=metric,
                        sensor_id=sensor_id,
                        hyperedge=hyperedge,
                        correlation_group=corr_group,
                        value=None,
                        status="MISSING_TELEMETRY",
                    )
                )
    return aligned


def _ols_slope(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2.0
    y_mean = statistics.fmean(values)
    num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))
    return num / den if den > 1e-12 else 0.0


def compute_baselines(
    aligned: list[AlignedBucket], warmup_fraction: float = 0.45
) -> dict[tuple[str, str, str], BaselineProfile]:
    """Compute robust median/MAD/IQR baselines per stream."""
    by_stream: dict[tuple[str, str, str], list[AlignedBucket]] = defaultdict(list)
    for b in aligned:
        by_stream[(b.service, b.metric, b.sensor_id)].append(b)

    profiles: dict[tuple[str, str, str], BaselineProfile] = {}
    for key, stream_buckets in by_stream.items():
        stream_buckets.sort(key=lambda b: b.bucket_index)
        cutoff = max(6, int(len(stream_buckets) * warmup_fraction))
        warm = stream_buckets[:cutoff]
        valid = [b.value for b in warm if b.value is not None]
        if not valid:
            valid = [b.value for b in stream_buckets if b.value is not None]
        if not valid:
            profiles[key] = BaselineProfile(
                service=key[0],
                metric=key[1],
                sensor_id=key[2],
                median=0.0,
                mad_scaled=1.0,
                iqr=1.0,
                baseline_slope=0.0,
                sample_count=0,
                missing_ratio=1.0,
            )
            continue

        med = statistics.median(valid)
        abs_devs = [abs(v - med) for v in valid]
        mad = statistics.median(abs_devs)
        mad_scaled = max(1.4826 * mad, max(abs(med) * 0.015, 0.05))
        sorted_v = sorted(valid)
        q1 = sorted_v[len(sorted_v) // 4]
        q3 = sorted_v[(3 * len(sorted_v)) // 4]
        iqr = max(q3 - q1, mad_scaled)
        missing_count = sum(1 for b in stream_buckets if b.status == "MISSING_TELEMETRY")
        profiles[key] = BaselineProfile(
            service=key[0],
            metric=key[1],
            sensor_id=key[2],
            median=round(med, 6),
            mad_scaled=round(mad_scaled, 6),
            iqr=round(iqr, 6),
            baseline_slope=round(_ols_slope(valid), 6),
            sample_count=len(valid),
            missing_ratio=round(missing_count / max(1, len(stream_buckets)), 4),
        )
    return profiles


def _adwin_detect(
    values: list[float],
    timestamps: list[float],
    scale: float,
    delta: float = 0.02,
) -> tuple[bool, float | None, float]:
    """ADWIN-style adaptive window changepoint detector using Hoeffding sub-window split."""
    n = len(values)
    if n < 12:
        return False, None, 0.0

    best_ratio = 0.0
    best_ts: float | None = None
    best_delta = 0.0
    norm_scale = max(scale, 1e-6)

    for split in range(5, n - 4):
        w0 = values[:split]
        w1 = values[split:]
        n0 = len(w0)
        n1 = len(w1)
        m = (n0 * n1) / (n0 + n1)
        eps_cut = math.sqrt((1.0 / (2.0 * m)) * math.log(4.0 * n / delta)) * norm_scale * 1.15
        diff = abs(statistics.fmean(w1) - statistics.fmean(w0))
        if diff >= eps_cut:
            ratio = diff / max(eps_cut, 1e-6)
            if ratio > best_ratio:
                best_ratio = ratio
                best_ts = timestamps[split]
                best_delta = diff / norm_scale

    return (best_ts is not None, best_ts, round(best_delta, 4))


def run_stream_detectors(
    aligned: list[AlignedBucket],
    baselines: dict[tuple[str, str, str], BaselineProfile],
    calibration_weights: dict[str, float] | None = None,
    static_thresholds: dict[str, float] | None = None,
) -> list[DetectorReading]:
    """Run Median/MAD-z, EWMA, CUSUM, and ADWIN detectors on every aligned stream."""
    weights = calibration_weights or {}
    thresholds = static_thresholds or DEFAULT_STATIC_THRESHOLDS

    by_stream: dict[tuple[str, str, str, str, str], list[AlignedBucket]] = defaultdict(list)
    for b in aligned:
        by_stream[(b.service, b.metric, b.sensor_id, b.hyperedge, b.correlation_group)].append(b)

    readings: list[DetectorReading] = []
    for key in sorted(by_stream.keys()):
        service, metric, sensor_id, hyperedge, corr_group = key
        stream_buckets = sorted(by_stream[key], key=lambda b: b.bucket_index)
        prof = baselines.get((service, metric, sensor_id))
        if prof is None:
            prof = compute_baselines(stream_buckets)[(service, metric, sensor_id)]

        valid_pairs = [(b.timestamp, b.value) for b in stream_buckets if b.value is not None]
        valid_vals = [v for _, v in valid_pairs]
        valid_ts = [t for t, _ in valid_pairs]
        missing_ratio = sum(1 for b in stream_buckets if b.value is None) / max(1, len(stream_buckets))

        if not valid_vals:
            readings.append(
                DetectorReading(
                    service=service,
                    metric=metric,
                    sensor_id=sensor_id,
                    hyperedge=hyperedge,
                    correlation_group=corr_group,
                    latest_value=None,
                    mad_z=0.0,
                    ewma_z=0.0,
                    cusum_pos=0.0,
                    cusum_neg=0.0,
                    adwin_drift=False,
                    adwin_changepoint_ts=None,
                    adwin_delta=0.0,
                    persistence_ratio=0.0,
                    missing_ratio=round(missing_ratio, 4),
                    raw_vote=0.0,
                    effective_vote=0.0,
                    discount_factor=1.0,
                    static_threshold_tripped=False,
                    series_values=[b.value for b in stream_buckets],
                    series_timestamps=[b.timestamp for b in stream_buckets],
                )
            )
            continue

        # Median/MAD-z, EWMA, and two-sided CUSUM
        alpha = 0.25
        ewma = prof.median
        ewma_sigma = prof.mad_scaled * math.sqrt(alpha / (2.0 - alpha))
        cusum_pos = 0.0
        cusum_neg = 0.0
        slack_k = 0.45
        elevated_flags: list[bool] = []
        last_mad_z = 0.0
        last_ewma_z = 0.0

        for v in valid_vals:
            mad_z = (v - prof.median) / max(prof.mad_scaled, 1e-6)
            ewma = alpha * v + (1.0 - alpha) * ewma
            ewma_z = (ewma - prof.median) / max(ewma_sigma, 1e-6)
            cusum_pos = max(0.0, cusum_pos + mad_z - slack_k)
            cusum_neg = max(0.0, cusum_neg - mad_z - slack_k)
            elevated_flags.append(abs(mad_z) >= 1.3 or abs(ewma_z) >= 1.2)
            last_mad_z = mad_z
            last_ewma_z = ewma_z

        tail_flags = elevated_flags[-8:]
        persistence = sum(1 for f in tail_flags if f) / max(1, len(tail_flags))
        adwin_drift, adwin_ts, adwin_delta = _adwin_detect(
            valid_vals, valid_ts, scale=max(prof.mad_scaled, prof.iqr * 0.5)
        )

        # Combine into bounded [0, 1] raw vote
        cusum_peak = max(cusum_pos, cusum_neg)
        cusum_score = min(1.0, cusum_peak / 18.0)
        mad_score = min(1.0, abs(last_mad_z) / 5.0)
        ewma_score = min(1.0, abs(last_ewma_z) / 5.0)
        adwin_score = min(1.0, adwin_delta / 3.5) if adwin_drift else 0.0

        cal_key = f"{service}:{metric}"
        cal_w = max(0.5, min(1.5, weights.get(cal_key, 1.0)))
        raw_vote = min(
            1.0,
            cal_w * (0.35 * cusum_score + 0.25 * ewma_score + 0.20 * mad_score + 0.20 * adwin_score),
        )
        if cusum_peak < 2.0 and not adwin_drift and abs(last_mad_z) < 1.5:
            raw_vote *= 0.25

        static_cap = thresholds.get(metric)
        static_tripped = static_cap is not None and valid_vals[-1] >= static_cap

        readings.append(
            DetectorReading(
                service=service,
                metric=metric,
                sensor_id=sensor_id,
                hyperedge=hyperedge,
                correlation_group=corr_group,
                latest_value=round(valid_vals[-1], 4),
                mad_z=round(last_mad_z, 4),
                ewma_z=round(last_ewma_z, 4),
                cusum_pos=round(cusum_pos, 4),
                cusum_neg=round(cusum_neg, 4),
                adwin_drift=adwin_drift,
                adwin_changepoint_ts=adwin_ts,
                adwin_delta=adwin_delta,
                persistence_ratio=round(persistence, 4),
                missing_ratio=round(missing_ratio, 4),
                raw_vote=round(raw_vote, 4),
                effective_vote=round(raw_vote, 4),
                discount_factor=1.0,
                static_threshold_tripped=static_tripped,
                series_values=[b.value for b in stream_buckets],
                series_timestamps=[b.timestamp for b in stream_buckets],
            )
        )

    return discount_correlated_duplicates(readings)


def _pearson(xs: list[float | None], ys: list[float | None]) -> float:
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 6:
        return 0.0
    a = [p[0] for p in pairs]
    b = [p[1] for p in pairs]
    ma = statistics.fmean(a)
    mb = statistics.fmean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den_a = math.sqrt(sum((x - ma) ** 2 for x in a))
    den_b = math.sqrt(sum((y - mb) ** 2 for y in b))
    if den_a < 1e-9 or den_b < 1e-9:
        return 0.0
    return max(-1.0, min(1.0, num / (den_a * den_b)))


def discount_correlated_duplicates(readings: list[DetectorReading]) -> list[DetectorReading]:
    """Discount correlated duplicate sensors within each hyperedge."""
    by_edge: dict[str, list[DetectorReading]] = defaultdict(list)
    for r in readings:
        by_edge[r.hyperedge].append(r)

    adjusted: list[DetectorReading] = []
    for edge in sorted(by_edge.keys()):
        group = by_edge[edge]
        n = len(group)
        for i, r_i in enumerate(group):
            redundancy = 0.0
            for j, r_j in enumerate(group):
                if i == j:
                    continue
                same_corr_group = bool(
                    r_i.correlation_group and r_i.correlation_group == r_j.correlation_group
                )
                corr = _pearson(r_i.series_values, r_j.series_values)
                if same_corr_group:
                    redundancy += max(0.85, max(0.0, corr))
                elif corr >= 0.90:
                    redundancy += corr
            discount = 1.0 / (1.0 + redundancy)
            eff = r_i.raw_vote * discount
            adjusted.append(
                DetectorReading(
                    service=r_i.service,
                    metric=r_i.metric,
                    sensor_id=r_i.sensor_id,
                    hyperedge=r_i.hyperedge,
                    correlation_group=r_i.correlation_group,
                    latest_value=r_i.latest_value,
                    mad_z=r_i.mad_z,
                    ewma_z=r_i.ewma_z,
                    cusum_pos=r_i.cusum_pos,
                    cusum_neg=r_i.cusum_neg,
                    adwin_drift=r_i.adwin_drift,
                    adwin_changepoint_ts=r_i.adwin_changepoint_ts,
                    adwin_delta=r_i.adwin_delta,
                    persistence_ratio=r_i.persistence_ratio,
                    missing_ratio=r_i.missing_ratio,
                    raw_vote=r_i.raw_vote,
                    effective_vote=round(eff, 4),
                    discount_factor=round(discount, 4),
                    static_threshold_tripped=r_i.static_threshold_tripped,
                    series_values=r_i.series_values,
                    series_timestamps=r_i.series_timestamps,
                )
            )
    return adjusted


def _tri(x: float, a: float, b: float, c: float) -> float:
    if x <= a or x >= c:
        return 0.0
    if x == b:
        return 1.0
    if x < b:
        return (x - a) / max(b - a, 1e-9)
    return (c - x) / max(c - b, 1e-9)


def _trap(x: float, a: float, b: float, c: float, d: float) -> float:
    if x <= a or x >= d:
        return 0.0
    if b <= x <= c:
        return 1.0
    if x < b:
        return (x - a) / max(b - a, 1e-9)
    return (d - x) / max(d - c, 1e-9)


def evaluate_mamdani_fuzzy(
    drift_strength: float,
    corroboration: float,
    persistence: float,
    missing_ratio: float,
    max_abs_mad_z: float,
) -> FuzzyEvaluation:
    """Bounded Mamdani fuzzy priority rule base with deterministic hard safety gates."""
    if missing_ratio > 0.60:
        return FuzzyEvaluation(
            drift_strength=round(drift_strength, 4),
            corroboration=round(corroboration, 4),
            persistence=round(persistence, 4),
            rule_activations={"hard_gate_missing_telemetry": 1.0},
            priority_score=78.0,
            verdict="TELEMETRY_BLIND_SPOT",
            hard_gate_reason=f"Missing telemetry ratio {missing_ratio:.0%} exceeds 60% safety limit.",
        )

    if max_abs_mad_z >= 25.0:
        return FuzzyEvaluation(
            drift_strength=round(drift_strength, 4),
            corroboration=round(corroboration, 4),
            persistence=round(persistence, 4),
            rule_activations={"hard_gate_extreme_excursion": 1.0},
            priority_score=96.0,
            verdict="CRITICAL_HARD_GATE",
            hard_gate_reason=f"Deterministic hard gate: |MAD-z|={max_abs_mad_z:.2f} >= 25.0.",
        )

    # Fuzzify inputs on [0, 1]
    d_low = _trap(drift_strength, -0.1, 0.0, 0.20, 0.42)
    d_med = _tri(drift_strength, 0.22, 0.50, 0.78)
    d_high = _trap(drift_strength, 0.58, 0.78, 1.0, 1.1)

    c_low = _trap(corroboration, -0.1, 0.0, 0.38, 0.55)
    c_med = _tri(corroboration, 0.46, 0.65, 0.84)
    c_high = _trap(corroboration, 0.72, 0.86, 1.0, 1.1)

    p_low = _trap(persistence, -0.1, 0.0, 0.25, 0.50)
    p_med = _tri(persistence, 0.30, 0.55, 0.80)
    p_high = _trap(persistence, 0.60, 0.80, 1.0, 1.1)

    # Mamdani rule base (min-AND)
    rules = {
        "R1_urgent_corroborated_drift": min(d_high, c_high),
        "R2_urgent_persistent_fusion": min(d_med, c_high, p_high),
        "R3_elevated_multi_signal": min(d_med, c_med, max(p_med, p_high)),
        "R4_elevated_strong_drift": min(d_high, c_med),
        "R5_whisper_single_source": min(max(d_med, d_high), c_low),
        "R6_whisper_emerging_lag": min(d_low, c_med, p_high),
        "R7_quiet_baseline": min(d_low, c_low, p_low),
    }

    # Aggregate output membership over [0, 100]
    out_quiet = rules["R7_quiet_baseline"]
    out_whisper = max(rules["R5_whisper_single_source"], rules["R6_whisper_emerging_lag"])
    out_elevated = max(rules["R3_elevated_multi_signal"], rules["R4_elevated_strong_drift"])
    out_urgent = max(rules["R1_urgent_corroborated_drift"], rules["R2_urgent_persistent_fusion"])

    num = 0.0
    den = 0.0
    for x in range(0, 101):
        xf = float(x)
        mu_q = min(out_quiet, _trap(xf, -1.0, 0.0, 18.0, 32.0))
        mu_w = min(out_whisper, _tri(xf, 22.0, 40.0, 56.0))
        mu_e = min(out_elevated, _tri(xf, 48.0, 66.0, 82.0))
        mu_u = min(out_urgent, _trap(xf, 72.0, 86.0, 100.0, 101.0))
        mu = max(mu_q, mu_w, mu_e, mu_u)
        num += xf * mu
        den += mu

    score = num / den if den > 1e-9 else 15.0
    if score >= 76.0:
        verdict = "URGENT"
    elif score >= 58.0:
        verdict = "ELEVATED"
    elif score >= 36.0:
        verdict = "WHISPER"
    else:
        verdict = "QUIET"

    return FuzzyEvaluation(
        drift_strength=round(drift_strength, 4),
        corroboration=round(corroboration, 4),
        persistence=round(persistence, 4),
        rule_activations={k: round(v, 4) for k, v in rules.items() if v > 0.0},
        priority_score=round(score, 2),
        verdict=verdict,
        hard_gate_reason=None,
    )


def adjudicate_hyperedges(
    readings: list[DetectorReading],
    active_mutes: list[MuteRule] | None = None,
    previous_states: dict[str, str] | None = None,
    enter_threshold: float = 58.0,
    exit_threshold: float = 40.0,
) -> list[IncidentVerdict]:
    """Run Alarm Court over topology hyperedges with hysteresis and mute enforcement."""
    mutes = active_mutes or []
    prev = previous_states or {}
    by_edge: dict[str, list[DetectorReading]] = defaultdict(list)
    for r in readings:
        by_edge[r.hyperedge].append(r)

    verdicts: list[IncidentVerdict] = []
    for edge in sorted(by_edge.keys()):
        group = by_edge[edge]
        raw_votes = sum(r.raw_vote for r in group)
        eff_votes = sum(r.effective_vote for r in group)
        saved = max(0.0, raw_votes - eff_votes)
        missing_streams = sum(1 for r in group if r.missing_ratio >= 0.20)
        mean_missing = statistics.fmean(r.missing_ratio for r in group)

        # Normalized fuzzy inputs
        drift_strength = max(
            (min(1.0, (max(r.cusum_pos, r.cusum_neg) / 16.0) * 0.65 + (0.35 if r.adwin_drift else 0.0)) for r in group),
            default=0.0,
        )
        corroboration = min(1.0, eff_votes / 2.2)
        active_persistences = [r.persistence_ratio for r in group if r.raw_vote >= 0.25]
        persistence = statistics.fmean(active_persistences) if active_persistences else 0.0
        max_mad = max((abs(r.mad_z) for r in group), default=0.0)

        fuzzy = evaluate_mamdani_fuzzy(
            drift_strength=drift_strength,
            corroboration=corroboration,
            persistence=persistence,
            missing_ratio=mean_missing,
            max_abs_mad_z=max_mad,
        )

        # Check quiet hours / mutes
        is_muted = any(m.target in (edge, "*") or any(m.target == r.service for r in group) for m in mutes)
        was_armed = prev.get(edge) == "ARMED"
        if is_muted and fuzzy.verdict not in ("CRITICAL_HARD_GATE", "TELEMETRY_BLIND_SPOT"):
            hyst = "MUTED"
        elif fuzzy.priority_score >= enter_threshold or (was_armed and fuzzy.priority_score > exit_threshold):
            hyst = "ARMED"
        else:
            hyst = "QUIET"

        latest_ts = max(
            (ts for r in group for ts in r.series_timestamps if r.series_timestamps),
            default=0.0,
        )
        inc_id = "inc-" + hashlib.sha256(f"{edge}:{int(latest_ts)}".encode("utf-8")).hexdigest()[:10]

        static_any = any(r.static_threshold_tripped for r in group)
        top_contributors = sorted(group, key=lambda r: r.effective_vote, reverse=True)
        if saved >= 0.4:
            dup_note = (
                f"Discounted {saved:.2f} redundant vote(s) from correlated duplicate sensors "
                f"(raw={raw_votes:.2f} -> effective={eff_votes:.2f})."
            )
        else:
            dup_note = (
                f"Fused {eff_votes:.2f} effective independent vote(s) across {len(group)} stream(s)."
            )

        static_note = (
            "Static thresholds remained silent." if not static_any else "Static threshold also tripped."
        )
        explanation = f"[{fuzzy.verdict}] {edge}: {dup_note} {static_note}"

        checks: list[str] = []
        for r in top_contributors[:3]:
            if r.adwin_drift or r.cusum_pos >= 4.0:
                checks.append(
                    f"Inspect {r.service}.{r.metric} ({r.sensor_id}): "
                    f"MAD-z={r.mad_z:+.2f}, CUSUM+={r.cusum_pos:.1f}, ADWIN={r.adwin_drift}."
                )
        if missing_streams > 0:
            checks.append(f"Verify telemetry shipper health for {missing_streams} stream(s) with gaps.")
        if not checks:
            checks.append("No immediate intervention required; continue passive radar watch.")

        verdicts.append(
            IncidentVerdict(
                incident_id=inc_id,
                hyperedge=edge,
                timestamp=latest_ts,
                verdict=fuzzy.verdict,
                priority_score=fuzzy.priority_score,
                hysteresis_state=hyst,
                raw_votes=round(raw_votes, 4),
                effective_votes=round(eff_votes, 4),
                duplicate_discount_saved=round(saved, 4),
                missing_telemetry_streams=missing_streams,
                fuzzy=fuzzy,
                contributing_streams=top_contributors,
                explanation=explanation,
                recommended_checks=checks,
            )
        )
    return verdicts


def replay_evaluation(
    events: list[TelemetryEvent],
    calibration_weights: dict[str, float] | None = None,
    bucket_seconds: float = 60.0,
) -> ReplaySummary:
    """Evaluate held-out sliding windows and compare against static thresholds."""
    aligned = align_telemetry_streams(events, bucket_seconds=bucket_seconds)
    baselines = compute_baselines(aligned, warmup_fraction=0.40)

    # Evaluate progressive prefix windows from bucket 18 to end
    max_idx = max((b.bucket_index for b in aligned), default=0)
    tp = fp = fn = static_tp = 0
    lead_buckets: list[int] = []
    first_sixth_hit: int | None = None
    first_static_hit: int | None = None

    windows = 0
    for end_idx in range(18, max_idx + 1, 3):
        windows += 1
        sub = [b for b in aligned if b.bucket_index <= end_idx]
        readings = run_stream_detectors(sub, baselines, calibration_weights=calibration_weights)
        verdicts = adjudicate_hyperedges(readings)
        by_edge = {v.hyperedge: v for v in verdicts}

        # Ground truth in demo fixture: checkout-pipeline drifts for end_idx >= 21; echo-cluster is benign noise
        checkout = by_edge.get("checkout-pipeline")
        echo = by_edge.get("echo-cluster")

        if end_idx >= 21:
            if checkout and checkout.verdict in ("ELEVATED", "URGENT", "CRITICAL_HARD_GATE"):
                tp += 1
                if first_sixth_hit is None:
                    first_sixth_hit = end_idx
            else:
                fn += 1
            if checkout and any(r.static_threshold_tripped for r in checkout.contributing_streams):
                static_tp += 1
                if first_static_hit is None:
                    first_static_hit = end_idx
        if echo and echo.verdict in ("ELEVATED", "URGENT"):
            fp += 1

    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    f1 = (2 * precision * recall) / max(1e-9, precision + recall) if (precision + recall) > 0 else 0.0
    if first_sixth_hit is not None:
        lead = (first_static_hit - first_sixth_hit) if first_static_hit is not None else (max_idx - first_sixth_hit)
        lead_buckets.append(max(0, lead))

    return ReplaySummary(
        total_windows=windows,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        static_baseline_tp=static_tp,
        early_lead_buckets=round(statistics.fmean(lead_buckets), 2) if lead_buckets else 0.0,
        calibration_weights=dict(calibration_weights or {}),
    )
