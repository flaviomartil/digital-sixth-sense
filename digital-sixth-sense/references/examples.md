# Digital Sixth Sense — Worked Input / Output Examples

## 1. Input Telemetry Record (JSON)

```json
{
  "timestamp": 1770000840.0,
  "service": "queue-worker",
  "metric": "queue_lag_ms",
  "value": 212.4,
  "sensor_id": "qw-main",
  "hyperedge": "checkout-pipeline",
  "correlation_group": ""
}
```

## 2. Example CLI Verdict (`sixth --dry-run demo --format json`)

```json
{
  "incident_id": "inc-4f9e2b1a0c",
  "hyperedge": "checkout-pipeline",
  "verdict": "URGENT",
  "priority_score": 84.2,
  "hysteresis_state": "ARMED",
  "raw_votes": 2.41,
  "effective_votes": 2.41,
  "duplicate_discount_saved": 0.0,
  "explanation": "[URGENT] checkout-pipeline: Fused 2.41 effective independent vote(s) across 3 stream(s). Static thresholds remained silent."
}
```

## 3. Correlated Duplicate Discounting (`echo-cluster`)

When four replica pods (`pod-replica-1` .. `pod-replica-4`) share `correlation_group: "redis-echo"` and emit the same minor latency bump:
- `raw_votes` is ~2.4
- `effective_votes` drops to ~0.6
- `verdict` stays `WHISPER` / `QUIET` instead of paging the on-call engineer for one pod hiccup.
