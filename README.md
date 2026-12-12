<p align="center">
  <img src="assets/logo.png" width="220" alt="Digital Sixth Sense logo" />
</p>

<h1 align="center">Digital Sixth Sense</h1>

<p align="center"><em>Notice the little signals before they become big problems.</em></p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" /></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/version-0.1.0-38bdf8.svg" alt="Version 0.1.0" /></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776ab.svg" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/platforms-Claude%20%7C%20Antigravity%20%7C%20Codex-0f172a.svg" alt="Supported Platforms" />
  <a href=".github/workflows/ci.yml"><img src="https://github.com/himanshu5trpth/digital-sixth-sense/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
</p>

Digital Sixth Sense (`sixth`) is a neurosymbolic local telemetry watcher and early-warning skill. It listens to authorized software and workflow streams (latency, retry counts, queue lag, memory slope, schema warnings), spots subtle multi-service drift long before static thresholds trip, discounts correlated duplicate pod echoes, and adjudicates alerts through a bounded Mamdani fuzzy court.

## Why it matters and who benefits

Fixed alert thresholds behave like smoke alarms that only wake up after the kitchen is already on fire. Meanwhile, noisy replica clusters can turn one minor hiccup into five identical pages. Digital Sixth Sense solves both sides of alert fatigue:

- **Developers and SREs**: Catch creeping queue lag, retry jitter, and memory slopes across linked services before a hard outage, without getting paged by duplicate pod echoes.
- **Researchers**: Inspect interpretable detector traces (Median/MAD-z, EWMA, CUSUM, ADWIN changepoints) alongside canonical JSON-LD provenance bundles.
- **Students and homelab builders**: Run a zero-dependency Python 3.11+ core locally with SQLite WAL persistence and a self-contained dark-mode HTML dossier.
- **Agentic workflows**: Connect `sixth mcp` over stdio JSON-RPC 2.0 to Claude, Antigravity, or ChatGPT / Codex with read-only defaults and digest-bound action intents.

## How it works

<p align="center">
  <img src="assets/overview.png" width="900" alt="Digital Sixth Sense Quick Overview" />
</p>

1. **Signal Soup (`connect`, `baseline`)**: Aligns irregular local service events onto uniform time buckets and explicitly marks gaps as `MISSING_TELEMETRY` instead of guessing zeros.
2. **Pattern Whisperer (`watch`)**: Runs streaming Median/MAD-z, EWMA, CUSUM, and ADWIN-style adaptive window drift detection, then discounts correlated duplicate sensors sharing a root hiccup.
3. **Alarm Court (`explain`, `feedback`, `replay`, `mute`)**: Evaluates a bounded Mamdani fuzzy priority rule base while keeping hard safety thresholds deterministic, enforcing hysteresis and quiet hours.

## See it run

<p align="center">
  <img src="assets/demo.gif" width="860" alt="Digital Sixth Sense CLI and HTML Dossier walkthrough" />
</p>

Full terminal output from the walkthrough is archived in [assets/demo-transcript.txt](assets/demo-transcript.txt).

## Platform packages

| Platform | Entry Point | Discovery / Manifest | Invocation |
|---|---|---|---|
| **Claude Code** | `.claude-plugin/plugin.json` | `.claude-plugin/marketplace.json`, `skills/sixth/SKILL.md` | `/sixth` or `sixth` |
| **Antigravity** | `plugin.json` | `.agents/plugins/marketplace.json`, `skills/sixth/SKILL.md` | `/sixth` or `sixth` |
| **ChatGPT / Codex** | `plugin.json` | `skills/digital-sixth-sense/SKILL.md` | `sixth` / MCP stdio |
| **Local CLI / Python** | `pyproject.toml`, `sixth`, `sixth.cmd` | `digital-sixth-sense/SKILL.md` | `sixth --help` |

## Install

### Claude Code
```bash
claude plugin marketplace add himanshu5trpth/digital-sixth-sense
claude plugin install digital-sixth-sense
```

### Antigravity
```bash
git clone https://github.com/himanshu5trpth/digital-sixth-sense.git
# Point Antigravity to .agents/plugins/marketplace.json or skills/sixth/SKILL.md
```

### ChatGPT / Codex
```bash
git clone https://github.com/himanshu5trpth/digital-sixth-sense.git
# Register plugin.json and MCP server: python3 -m digital_sixth_sense.cli mcp (PYTHONPATH=src)
```

### Local pip or direct ZIP
```bash
pip install git+https://github.com/himanshu5trpth/digital-sixth-sense.git
# Or download the ZIP from GitHub Releases / Code -> Download ZIP and run:
./sixth --help          # POSIX
sixth.cmd --help        # Windows
```

## Quick start

```bash
# Check environment and SQLite WAL readiness
sixth --no-color doctor

# Run the deterministic multi-service demo without writing to disk
sixth --dry-run demo

# Generate the dark-mode interactive HTML Fuzzy Court Dossier
sixth --dry-run demo --format html --output dossier.html

# Compare Digital Sixth Sense against static thresholds on held-out windows
sixth --dry-run replay

# Verify detector determinism and JSON-LD integrity digest
sixth verify
```

## Detailed workflow

<p align="center">
  <img src="assets/architecture.png" width="960" alt="Digital Sixth Sense Full Component Architecture" />
</p>

### 1. Signal Soup and Policy Gate
Incoming local JSON, JSONL, or CSV telemetry is screened by `policy.py` to reject human-surveillance fields and block directory traversal outside the workspace. Valid software events are aligned onto uniform time buckets in `engine.py`, preserving missing intervals as `MISSING_TELEMETRY`, and stored in a local SQLite WAL database (`storage.py`).

### 2. Pattern Whisperer and Duplicate Discounting
Each aligned stream runs four interpretable detectors: Median/MAD z-score, EWMA residual, two-sided CUSUM accumulator, and an ADWIN-style Hoeffding sub-window changepoint test. Streams linked by a topology hyperedge are checked for pairwise correlation and shared `correlation_group` tags; redundant echo sensors are discounted by `1 / (1 + sum_corr)` so one root hiccup cannot cast five fake votes.

### 3. Alarm Court, Safety Gates, and Quiet Hours
Deterministic hard gates (`TELEMETRY_BLIND_SPOT` when missing telemetry exceeds 60%, `CRITICAL_HARD_GATE` on extreme excursions) bypass fuzzy softening. Everything else passes through a bounded Mamdani fuzzy rule base over `drift_strength`, `corroboration`, and `persistence`, producing a `[0, 100]` priority score with hysteresis (`enter >= 58`, `exit <= 40`), quiet-hour `mute` rules, and digest-bound `ActionIntent` audit logging.

### 4. Outputs and MCP 2026 Integration
Verdicts render to ANSI-aware terminal text, JSON, canonical JSON-LD with a SHA-256 `integrityDigest`, Markdown, or a self-contained dark-mode HTML **Multi-Stream Waveform & Fuzzy Court Dossier**. Every mutating or read-only inspection capability is also exposed over stdio JSON-RPC 2.0 via `sixth mcp`.

## Commands and options

Global options: `--help`, `--version`, `--config`, `--output`, `--format {text,json,jsonld,markdown,html}`, `--verbose`, `--quiet`, `--dry-run`, `--no-color`, `--db`.

Use `sixth connect snapshot.prom` or `sixth watch --source snapshot.prom` to read
local [Prometheus text exposition](https://prometheus.io/docs/instrumenting/exposition_formats/)
with standard metric names. Samples without an explicit timestamp use the file's
modification time. If a file contains timestamped snapshots with repeated counter
series, adjacent observations also emit `.delta` and per-second `.rate` metrics.

| Command | Purpose |
|---|---|
| `doctor` | Verify Python 3.11+ stdlib readiness and SQLite WAL status |
| `demo` | Run the deterministic 3-hyperedge subtle-drift fixture |
| `inspect` | Inspect stored events, baselines, active mutes, and incidents |
| `connect <file>` | Ingest authorized local JSON, JSONL, CSV, or Prometheus telemetry |
| `baseline` | Compute Median/MAD/IQR baselines per stream |
| `watch [--source <file>]` | Run streaming detectors on stored events or a local source |
| `explain [target]` | Print Mamdani rule activations and stream votes for a hyperedge |
| `feedback <id> <label>` | Record `true_positive`, `false_positive`, or `noisy` calibration |
| `replay` | Evaluate precision, recall, F1, and early lead time on held-out windows |
| `mute <target>` | Set audited quiet hours for a service or hyperedge |
| `verify` | Check detector determinism and JSON-LD SHA-256 digest |
| `export` | Export incidents as JSON-LD, HTML, Markdown, or JSON |
| `mcp` | Start the stdio MCP 2026 JSON-RPC 2.0 server |
| `install-host <host>` | Print integration snippets for `claude`, `antigravity`, or `codex` |

## Testing

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

## License

MIT License. Copyright (c) 2026 Himanshu Tripathi. See [LICENSE](LICENSE).
