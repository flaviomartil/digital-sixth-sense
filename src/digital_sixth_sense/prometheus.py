"""Parse local Prometheus text snapshots as software telemetry."""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from .policy import PolicyViolationError, canonical_digest, validate_telemetry_record

_NAME = r"[a-zA-Z_:][a-zA-Z0-9_:]*"
_QUOTED = r'"(?:[^"\\]|\\["\\n])*"'
_SAMPLE = re.compile(
    rf"(?P<metric>{_NAME})"
    rf"(?:[ \t]*\{{(?P<labels>(?:[^}}\"]|{_QUOTED})*)\}})?"
    r"[ \t]+(?P<value>\S+)(?:[ \t]+(?P<time>[+-]?[0-9]+))?"
)
_LABEL = re.compile(
    rf"\s*(?P<key>[a-zA-Z_][a-zA-Z0-9_]*|{_QUOTED})\s*=\s*"
    rf"(?P<value>{_QUOTED})\s*(?:,|$)"
)
_TYPE = re.compile(rf"#\s*TYPE\s+({_NAME})\s+(counter|gauge|histogram|summary|untyped)")
_ESCAPE = re.compile(r'\\(["\\n])')


def _unquote(text: str) -> str:
    return _ESCAPE.sub(lambda match: "\n" if match[1] == "n" else match[1], text[1:-1])


def _labels(text: str) -> dict[str, str]:
    labels = {}
    offset = 0
    while text[offset:].strip():
        match = _LABEL.match(text, offset)
        if not match:
            raise ValueError("Invalid Prometheus label set.")
        key = match["key"]
        if key.startswith('"'):
            key = _unquote(key)
        if key in labels:
            raise ValueError(f"Duplicate Prometheus label {key!r}.")
        labels[key] = _unquote(match["value"])
        offset = match.end()
    return labels


def _sample(line: str, default_time: float) -> tuple[dict[str, Any], bool] | None:
    match = _SAMPLE.fullmatch(line)
    if not match:
        raise ValueError("Invalid Prometheus sample.")
    labels = _labels(match["labels"] or "")
    validate_telemetry_record({"metadata": labels})
    value = float(match["value"])
    if not math.isfinite(value):
        return None
    milliseconds = int(match["time"]) if match["time"] is not None else None
    if milliseconds is not None and not -(2**63) <= milliseconds < 2**63:
        raise ValueError("Prometheus timestamps must fit in a signed 64-bit integer.")
    service = labels.get("service") or labels.get("job") or "prometheus"
    instance = labels.get("instance") or labels.get("pod") or service
    # All labels distinguish streams even when two series share the same instance.
    sensor = f"{instance}:{canonical_digest(labels)[:16]}" if labels else instance
    sample = {
        "timestamp": default_time if milliseconds is None else milliseconds / 1000,
        "service": service,
        "metric": match["metric"],
        "value": value,
        "sensor_id": sensor,
        "hyperedge": labels.get("hyperedge") or service,
    }
    return sample, milliseconds is not None


def _counter_observations(
    sample: dict[str, Any], previous: dict[str, Any]
) -> Iterator[dict[str, Any]]:
    elapsed = sample["timestamp"] - previous["timestamp"]
    if elapsed <= 0:
        return
    current = sample["value"]
    older = previous["value"]
    delta = current - older if current >= older else current
    yield {**sample, "metric": f"{sample['metric']}.delta", "value": delta}
    yield {**sample, "metric": f"{sample['metric']}.rate", "value": delta / elapsed}


def prometheus_records(path: Path) -> Iterator[dict[str, Any]]:
    """Read classic text exposition, deriving counter deltas from timestamped samples."""
    types: dict[str, str] = {}
    samples: list[tuple[dict[str, Any], bool]] = []
    with path.open(encoding="utf-8") as stream:
        default_time = path.stat().st_mtime
        for line_number, raw in enumerate(stream, start=1):
            line = raw.strip()
            if not line:
                continue
            try:
                if line.startswith("#"):
                    if match := _TYPE.fullmatch(line):
                        name, kind = match.groups()
                        if types.setdefault(name, kind) != kind:
                            raise ValueError(f"Conflicting types for metric {name!r}.")
                    continue
                sample = _sample(line, default_time)
                if sample is not None:
                    samples.append(sample)
            except PolicyViolationError as exc:
                raise PolicyViolationError(f"{path.name}, line {line_number}: {exc}") from exc
            except ValueError as exc:
                raise ValueError(f"{path.name}, line {line_number}: {exc}") from exc

    counters: dict[tuple[str, str, str], dict[str, Any]] = {}
    for sample, has_timestamp in sorted(samples, key=lambda item: item[0]["timestamp"]):
        name = sample["metric"]
        yield sample
        if not has_timestamp or types.get(name) != "counter" or sample["value"] < 0:
            continue
        key = (sample["service"], name, sample["sensor_id"])
        previous = counters.get(key)
        if previous is not None:
            yield from _counter_observations(sample, previous)
        counters[key] = sample
