---
name: digital-sixth-sense
description: Notice the little signals before they become big problems. Neurosymbolic multi-stream drift detection, correlated-duplicate discounting, and Mamdani fuzzy alarm court for local software telemetry.
---

# Digital Sixth Sense

Full skill entry point for **Digital Sixth Sense** (`sixth` / `/sixth`).

## Capabilities
- Aligns irregular local service telemetry and flags gaps as `MISSING_TELEMETRY`.
- Runs interpretable detectors: Median/MAD robust z-score, EWMA, CUSUM, and ADWIN-style adaptive window drift detection.
- Groups topology-connected coincidences via resource hyperedges while discounting correlated duplicate sensors.
- Evaluates a bounded Mamdani fuzzy rule base with deterministic hard safety gates, hysteresis, quiet hours (`mute`), and held-out `replay`.

## Bundled Helpers
- `scripts/run_watch.py`: Standalone runner for local telemetry files.
- `references/examples.md`: Worked input/output examples.
- `assets/sample_telemetry.json`: Ready-to-run multi-service telemetry fixture.
