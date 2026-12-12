---
name: sixth
description: Notice the little signals before they become big problems. Use when analyzing local service telemetry, detecting subtle multi-stream drift (queue creep, retry jitter, memory slope), discounting correlated duplicate pod logs, or adjudicating fuzzy early-warning alerts via `sixth` or `/sixth`.
---

# Digital Sixth Sense (`/sixth`)

Notice subtle multi-service drift before static thresholds wake up.

## Quick Commands

```bash
sixth --no-color doctor
sixth --dry-run demo
sixth demo --format html --output dossier.html
sixth watch --source skills/sixth/assets/sample_telemetry.json
sixth explain checkout-pipeline
sixth replay
```

## Workflow

1. **Signal Soup (`connect`, `baseline`)**: Normalize authorized local service telemetry (latency, retries, queue lag, memory, schema warnings). Missing buckets stay explicitly tagged as `MISSING_TELEMETRY`.
2. **Pattern Whisperer (`watch`)**: Run Median/MAD-z, EWMA, two-sided CUSUM, and ADWIN-style adaptive window drift detection. Discount correlated duplicate sensors so one root hiccup cannot cast five fake votes.
3. **Alarm Court (`explain`, `feedback`, `replay`, `mute`)**: Evaluate a bounded Mamdani fuzzy rule base with deterministic hard safety gates, hysteresis, and cooldowns.

## Bundled Helpers
- `scripts/run_watch.py`: Zero-dependency runner for local JSON/JSONL/CSV telemetry.
- `references/examples.md`: Worked input/output pairs and expected JSON-LD dossier structure.
- `assets/sample_telemetry.json`: Sample multi-service telemetry fixture.
