"""Core data models for Digital Sixth Sense."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class TelemetryEvent:
    """Single authorized local software/workflow telemetry observation."""

    timestamp: float
    service: str
    metric: str
    value: float
    sensor_id: str = "default"
    hyperedge: str = "core-pipeline"
    correlation_group: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AlignedBucket:
    """Time-aligned bucket for one (service, metric, sensor_id) stream."""

    bucket_index: int
    timestamp: float
    service: str
    metric: str
    sensor_id: str
    hyperedge: str
    correlation_group: str
    value: float | None
    status: str  # "OK" or "MISSING_TELEMETRY"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class BaselineProfile:
    """Robust baseline statistics for a single stream."""

    service: str
    metric: str
    sensor_id: str
    median: float
    mad_scaled: float
    iqr: float
    baseline_slope: float
    sample_count: int
    missing_ratio: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DetectorReading:
    """Per-stream interpretable detector outputs at the end of a watch window."""

    service: str
    metric: str
    sensor_id: str
    hyperedge: str
    correlation_group: str
    latest_value: float | None
    mad_z: float
    ewma_z: float
    cusum_pos: float
    cusum_neg: float
    adwin_drift: bool
    adwin_changepoint_ts: float | None
    adwin_delta: float
    persistence_ratio: float
    missing_ratio: float
    raw_vote: float
    effective_vote: float
    discount_factor: float
    static_threshold_tripped: bool
    series_values: list[float | None] = field(default_factory=list)
    series_timestamps: list[float] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FuzzyEvaluation:
    """Bounded Mamdani fuzzy inference breakdown."""

    drift_strength: float
    corroboration: float
    persistence: float
    rule_activations: dict[str, float]
    priority_score: float
    verdict: str  # "QUIET", "WHISPER", "ELEVATED", "URGENT", "CRITICAL_HARD_GATE", "TELEMETRY_BLIND_SPOT"
    hard_gate_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class IncidentVerdict:
    """Alarm Court decision for one topology hyperedge."""

    incident_id: str
    hyperedge: str
    timestamp: float
    verdict: str
    priority_score: float
    hysteresis_state: str  # "ARMED", "SUPPRESSED_COOLDOWN", "MUTED", "QUIET"
    raw_votes: float
    effective_votes: float
    duplicate_discount_saved: float
    missing_telemetry_streams: int
    fuzzy: FuzzyEvaluation
    contributing_streams: list[DetectorReading]
    explanation: str
    recommended_checks: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "hyperedge": self.hyperedge,
            "timestamp": self.timestamp,
            "verdict": self.verdict,
            "priority_score": self.priority_score,
            "hysteresis_state": self.hysteresis_state,
            "raw_votes": self.raw_votes,
            "effective_votes": self.effective_votes,
            "duplicate_discount_saved": self.duplicate_discount_saved,
            "missing_telemetry_streams": self.missing_telemetry_streams,
            "fuzzy": self.fuzzy.to_dict(),
            "contributing_streams": [s.to_dict() for s in self.contributing_streams],
            "explanation": self.explanation,
            "recommended_checks": list(self.recommended_checks),
        }


@dataclass(frozen=True)
class ActionIntent:
    """Digest-bound intent required before any mutating operation."""

    action: str
    target: str
    actor: str
    timestamp: str
    payload_digest: str
    intent_digest: str
    dry_run: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class MuteRule:
    """Quiet-hours or hyperedge mute rule."""

    rule_id: str
    target: str
    reason: str
    created_at: float
    expires_at: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FeedbackRecord:
    """Operator feedback on an incident verdict."""

    feedback_id: str
    incident_id: str
    label: str  # "true_positive", "false_positive", "noisy"
    note: str
    timestamp: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ReplaySummary:
    """Held-out evaluation summary for replay calibration."""

    total_windows: int
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float
    static_baseline_tp: int
    early_lead_buckets: float
    calibration_weights: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
