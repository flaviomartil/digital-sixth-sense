"""CLI entry point for Digital Sixth Sense (`sixth`)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from . import __version__
from .engine import (
    adjudicate_hyperedges,
    align_telemetry_streams,
    compute_baselines,
    generate_demo_telemetry,
    load_telemetry_file,
    replay_evaluation,
    run_stream_detectors,
)
from .mcp_server import run_stdio_server
from .models import FeedbackRecord, MuteRule
from .policy import PolicyViolationError, canonical_digest, create_action_intent, resolve_safe_path
from .reports import format_replay, format_verdicts
from .storage import SixthStorage, build_jsonld_bundle


def _load_config(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Config file not found: {path}")
    return json.loads(p.read_text(encoding="utf-8"))


def _write_or_print(content: str, output_path: str | None, quiet: bool, base_dir: Path) -> None:
    if output_path:
        target = resolve_safe_path(base_dir, output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        if not quiet:
            print(f"Wrote output to {target}")
    else:
        if not quiet:
            print(content)


def _get_storage(args: argparse.Namespace, cfg: dict[str, Any]) -> SixthStorage:
    db_rel = getattr(args, "db", None) or cfg.get("db_path") or ".sixth/sixth.db"
    safe_db = resolve_safe_path(Path.cwd(), db_rel)
    return SixthStorage(safe_db)


def _cmd_doctor(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    db_rel = getattr(args, "db", None) or cfg.get("db_path") or ".sixth/sixth.db"
    info = {
        "status": "ok",
        "tool": "digital-sixth-sense",
        "alias": "sixth",
        "version": __version__,
        "python": sys.version.split()[0],
        "stdlib_only": True,
        "db_path": db_rel,
        "db_exists": Path(db_rel).exists(),
        "personality": "Radar ears perked. Static thresholds still napping.",
    }
    if args.format in ("json", "jsonld"):
        _write_or_print(json.dumps(info, indent=2), args.output, args.quiet, Path.cwd())
    else:
        lines = [
            f"Digital Sixth Sense v{__version__} — Doctor Check",
            f"  Status:      {info['status']} ({info['personality']})",
            f"  Python:      {info['python']} (stdlib-only core: {info['stdlib_only']})",
            f"  SQLite WAL:  {info['db_path']} (exists={info['db_exists']})",
        ]
        _write_or_print("\n".join(lines), args.output, args.quiet, Path.cwd())
    return 0


def _cmd_demo(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    seed = int(getattr(args, "seed", 42))
    events = generate_demo_telemetry(seed=seed)
    aligned = align_telemetry_streams(events, bucket_seconds=float(cfg.get("bucket_seconds", 60.0)))
    baselines = compute_baselines(aligned)
    readings = run_stream_detectors(aligned, baselines)
    verdicts = adjudicate_hyperedges(readings)

    if not args.dry_run:
        store = _get_storage(args, cfg)
        ev_intent = create_action_intent("demo-ingest", str(store.db_path), [e.to_dict() for e in events])
        store.insert_events(events, ev_intent)
        bl_list = list(baselines.values())
        bl_intent = create_action_intent("demo-baseline", str(store.db_path), [b.to_dict() for b in bl_list])
        store.save_baselines(bl_list, bl_intent)
        inc_intent = create_action_intent("demo-verdicts", str(store.db_path), [v.to_dict() for v in verdicts])
        store.save_incidents(verdicts, inc_intent)

    rendered = format_verdicts(
        verdicts, fmt=args.format, no_color=args.no_color, source_label=f"demo-seed-{seed}"
    )
    _write_or_print(rendered, args.output, args.quiet, Path.cwd())
    return 0


def _cmd_inspect(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    stats = store.stats()
    incidents = store.list_incidents()
    mutes = [m.to_dict() for m in store.active_mutes()]
    payload = {"stats": stats, "active_mutes": mutes, "recent_incidents": incidents[:10]}
    if args.format in ("json", "jsonld"):
        _write_or_print(json.dumps(payload, indent=2), args.output, args.quiet, Path.cwd())
    else:
        lines = [
            f"Digital Sixth Sense — Local Store Inspection ({store.db_path})",
            f"  Events={stats['events']} | Baselines={stats['baselines']} | "
            f"Incidents={stats['incidents']} | Audit={stats['audit_log']}",
            f"  Active mutes: {len(mutes)}",
        ]
        for inc in incidents[:5]:
            lines.append(
                f"  - {inc['incident_id']} [{inc['verdict']}] {inc['hyperedge']} "
                f"(score={inc['priority_score']})"
            )
        _write_or_print("\n".join(lines), args.output, args.quiet, Path.cwd())
    return 0


def _cmd_connect(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    src = resolve_safe_path(Path.cwd(), args.source)
    events = load_telemetry_file(src)
    store = _get_storage(args, cfg)
    intent = create_action_intent(
        "connect",
        str(store.db_path),
        [e.to_dict() for e in events],
        dry_run=args.dry_run,
    )
    count = store.insert_events(events, intent)
    msg = (
        f"{'[DRY-RUN] Would ingest' if args.dry_run else 'Ingested'} "
        f"{count} authorized telemetry event(s) from {src.name}."
    )
    _write_or_print(msg, args.output, args.quiet, Path.cwd())
    return 0


def _cmd_baseline(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    events = store.load_events()
    if not events:
        events = generate_demo_telemetry(seed=42)
    aligned = align_telemetry_streams(events, bucket_seconds=float(cfg.get("bucket_seconds", 60.0)))
    profiles = list(compute_baselines(aligned).values())
    intent = create_action_intent(
        "baseline",
        str(store.db_path),
        [p.to_dict() for p in profiles],
        dry_run=args.dry_run,
    )
    saved = store.save_baselines(profiles, intent)
    if args.format in ("json", "jsonld"):
        _write_or_print(
            json.dumps([p.to_dict() for p in profiles], indent=2), args.output, args.quiet, Path.cwd()
        )
    else:
        _write_or_print(
            f"{'[DRY-RUN] Computed' if args.dry_run else 'Saved'} {saved} robust Median/MAD baseline profile(s).",
            args.output,
            args.quiet,
            Path.cwd(),
        )
    return 0


def _cmd_watch(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    if getattr(args, "source", None):
        src = resolve_safe_path(Path.cwd(), args.source)
        events = load_telemetry_file(src)
        source_label = src.name
    else:
        events = store.load_events()
        source_label = "sqlite-wal"
        if not events:
            events = generate_demo_telemetry(seed=42)
            source_label = "demo-fallback"

    aligned = align_telemetry_streams(events, bucket_seconds=float(cfg.get("bucket_seconds", 60.0)))
    baselines = store.load_baselines() or compute_baselines(aligned)
    cal = store.load_calibration_weights()
    readings = run_stream_detectors(aligned, baselines, calibration_weights=cal)
    verdicts = adjudicate_hyperedges(readings, active_mutes=store.active_mutes())

    if not args.dry_run:
        intent = create_action_intent("watch", str(store.db_path), [v.to_dict() for v in verdicts])
        store.save_incidents(verdicts, intent)

    rendered = format_verdicts(verdicts, fmt=args.format, no_color=args.no_color, source_label=source_label)
    _write_or_print(rendered, args.output, args.quiet, Path.cwd())
    return 0


def _cmd_explain(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    target = args.target
    incidents = store.list_incidents()
    matched = [i for i in incidents if i["incident_id"] == target or i["hyperedge"] == target]
    if not matched:
        events = generate_demo_telemetry(seed=42)
        aligned = align_telemetry_streams(events)
        verdicts = adjudicate_hyperedges(run_stream_detectors(aligned, compute_baselines(aligned)))
        matched = [v.to_dict() for v in verdicts if v.hyperedge == target or v.incident_id == target]
    if not matched:
        raise ValueError(f"No incident or hyperedge matching '{target}' found.")

    if args.format in ("json", "jsonld"):
        _write_or_print(json.dumps(matched, indent=2), args.output, args.quiet, Path.cwd())
    else:
        inc = matched[0]
        lines = [
            f"Explain: {inc['hyperedge']} ({inc['incident_id']})",
            f"  Verdict: {inc['verdict']} | Priority: {inc['priority_score']}/100 | State: {inc['hysteresis_state']}",
            f"  Votes: raw={inc['raw_votes']} -> effective={inc['effective_votes']} (saved={inc['duplicate_discount_saved']})",
            f"  Rules: {json.dumps(inc['fuzzy']['rule_activations'])}",
            f"  Explanation: {inc['explanation']}",
        ]
        _write_or_print("\n".join(lines), args.output, args.quiet, Path.cwd())
    return 0


def _cmd_feedback(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    now = time.time()
    fb_id = "fb-" + hashlib.sha256(f"{args.incident_id}:{now}".encode("utf-8")).hexdigest()[:10]
    rec = FeedbackRecord(
        feedback_id=fb_id,
        incident_id=args.incident_id,
        label=args.label,
        note=args.note or "",
        timestamp=now,
    )
    intent = create_action_intent("feedback", str(store.db_path), rec.to_dict(), dry_run=args.dry_run)
    store.add_feedback(rec, intent)

    # Adjust bounded calibration weights
    weights = store.load_calibration_weights()
    inc = store.load_incident(args.incident_id)
    delta = 0.08 if args.label == "true_positive" else (-0.10 if args.label == "false_positive" else -0.05)
    if inc:
        for s in inc.get("contributing_streams", []):
            key = f"{s['service']}:{s['metric']}"
            weights[key] = round(max(0.5, min(1.5, weights.get(key, 1.0) + delta)), 4)
        w_intent = create_action_intent("calibrate", str(store.db_path), weights, dry_run=args.dry_run)
        store.save_calibration_weights(weights, w_intent)

    _write_or_print(
        f"{'[DRY-RUN] Recorded' if args.dry_run else 'Recorded'} feedback {fb_id} ({args.label}) for {args.incident_id}.",
        args.output,
        args.quiet,
        Path.cwd(),
    )
    return 0


def _cmd_replay(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    events = store.load_events() or generate_demo_telemetry(seed=int(getattr(args, "seed", 42)))
    cal = store.load_calibration_weights()
    summary = replay_evaluation(events, calibration_weights=cal)
    rendered = format_replay(summary, fmt=args.format, no_color=args.no_color)
    _write_or_print(rendered, args.output, args.quiet, Path.cwd())
    return 0


def _cmd_mute(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    now = time.time()
    expires = now + float(args.minutes) * 60.0
    rule_id = "mute-" + hashlib.sha256(f"{args.target}:{now}".encode("utf-8")).hexdigest()[:8]
    mute = MuteRule(
        rule_id=rule_id,
        target=args.target,
        reason=args.reason or "quiet-hours",
        created_at=now,
        expires_at=expires,
    )
    intent = create_action_intent("mute", str(store.db_path), mute.to_dict(), dry_run=args.dry_run)
    store.add_mute(mute, intent)
    _write_or_print(
        f"{'[DRY-RUN] Muted' if args.dry_run else 'Muted'} '{args.target}' for {args.minutes}m ({rule_id}).",
        args.output,
        args.quiet,
        Path.cwd(),
    )
    return 0


def _cmd_verify(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    events = generate_demo_telemetry(seed=42)
    aligned = align_telemetry_streams(events)
    baselines = compute_baselines(aligned)
    v1 = adjudicate_hyperedges(run_stream_detectors(aligned, baselines))
    v2 = adjudicate_hyperedges(run_stream_detectors(aligned, baselines))
    deterministic = [x.to_dict() for x in v1] == [x.to_dict() for x in v2]
    bundle = build_jsonld_bundle(v1, source_label="verify-check")
    digest_ok = isinstance(bundle.get("sixth:integrityDigest"), str) and len(bundle["sixth:integrityDigest"]) == 64

    payload = {
        "deterministic": deterministic,
        "jsonld_digest_valid": digest_ok,
        "integrity_digest": bundle["sixth:integrityDigest"],
        "hyperedges_checked": len(v1),
    }
    if args.format in ("json", "jsonld"):
        _write_or_print(json.dumps(payload, indent=2), args.output, args.quiet, Path.cwd())
    else:
        _write_or_print(
            f"Verify: deterministic={deterministic}, jsonld_digest_valid={digest_ok}, "
            f"digest={bundle['sixth:integrityDigest'][:16]}...",
            args.output,
            args.quiet,
            Path.cwd(),
        )
    return 0 if (deterministic and digest_ok) else 1


def _cmd_export(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    store = _get_storage(args, cfg)
    events = store.load_events() or generate_demo_telemetry(seed=42)
    aligned = align_telemetry_streams(events)
    verdicts = adjudicate_hyperedges(run_stream_detectors(aligned, compute_baselines(aligned)))
    fmt = args.format if args.format != "text" else "jsonld"
    rendered = format_verdicts(verdicts, fmt=fmt, no_color=args.no_color, source_label="export")
    _write_or_print(rendered, args.output, args.quiet, Path.cwd())
    return 0


def _cmd_install_host(args: argparse.Namespace, cfg: dict[str, Any]) -> int:
    host = args.host
    snippets = {
        "claude": {
            "command": "claude plugin marketplace add himanshu5trpth/digital-sixth-sense",
            "install": "claude plugin install digital-sixth-sense",
            "mcp": {"command": "sixth", "args": ["mcp"]},
        },
        "antigravity": {
            "marketplace": ".agents/plugins/marketplace.json",
            "skill_path": "skills/sixth/SKILL.md",
            "mcp": {"command": "sixth", "args": ["mcp"]},
        },
        "codex": {
            "manifest": "plugin.json",
            "skill_path": "skills/digital-sixth-sense/SKILL.md",
            "mcp": {"command": "sixth", "args": ["mcp"]},
        },
    }
    info = snippets[host]
    if args.format in ("json", "jsonld"):
        _write_or_print(json.dumps(info, indent=2), args.output, args.quiet, Path.cwd())
    else:
        _write_or_print(
            f"Host integration ({host}):\n" + json.dumps(info, indent=2),
            args.output,
            args.quiet,
            Path.cwd(),
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=argparse.SUPPRESS, help="Path to JSON configuration file.")
    common.add_argument("--output", "-o", default=argparse.SUPPRESS, help="Write output to a contained path.")
    common.add_argument(
        "--format",
        "-f",
        choices=["text", "json", "jsonld", "markdown", "html"],
        default=argparse.SUPPRESS,
        help="Output format.",
    )
    common.add_argument("--verbose", "-v", action="store_true", default=argparse.SUPPRESS, help="Verbose diagnostics.")
    common.add_argument("--quiet", "-q", action="store_true", default=argparse.SUPPRESS, help="Suppress stdout.")
    common.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS, help="Preview without mutating SQLite.")
    common.add_argument("--no-color", action="store_true", default=argparse.SUPPRESS, help="Disable ANSI color.")
    common.add_argument("--db", default=argparse.SUPPRESS, help="SQLite WAL database path (default: .sixth/sixth.db).")

    parser = argparse.ArgumentParser(
        prog="sixth",
        parents=[common],
        description="Digital Sixth Sense: Notice the little signals before they become big problems.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", parents=[common], help="Check environment and SQLite WAL readiness.")

    p_demo = sub.add_parser("demo", parents=[common], help="Run the deterministic multi-service demo.")
    p_demo.add_argument("--seed", type=int, default=42, help="Deterministic fixture seed.")

    sub.add_parser("inspect", parents=[common], help="Inspect local SQLite store and recent verdicts.")

    p_conn = sub.add_parser("connect", parents=[common], help="Ingest authorized local telemetry JSON/JSONL/CSV.")
    p_conn.add_argument("source", help="Path to telemetry file inside workspace.")

    sub.add_parser("baseline", parents=[common], help="Compute robust Median/MAD baselines.")

    p_watch = sub.add_parser("watch", parents=[common], help="Run streaming detectors and Alarm Court.")
    p_watch.add_argument("--source", help="Optional telemetry file to watch directly.")

    p_exp = sub.add_parser("explain", parents=[common], help="Explain fuzzy rules and votes for an incident/hyperedge.")
    p_exp.add_argument("target", nargs="?", default="checkout-pipeline", help="Incident ID or hyperedge name.")

    p_fb = sub.add_parser("feedback", parents=[common], help="Record operator feedback and calibrate sensitivity.")
    p_fb.add_argument("incident_id", help="Incident ID.")
    p_fb.add_argument("label", choices=["true_positive", "false_positive", "noisy"], help="Verdict label.")
    p_fb.add_argument("--note", default="", help="Optional operator note.")

    p_rep = sub.add_parser("replay", parents=[common], help="Evaluate precision/recall/lead-time on held-out windows.")
    p_rep.add_argument("--seed", type=int, default=42, help="Fixture seed if DB is empty.")

    p_mute = sub.add_parser("mute", parents=[common], help="Set quiet hours for a hyperedge or service.")
    p_mute.add_argument("target", help="Hyperedge or service name (or '*').")
    p_mute.add_argument("--minutes", type=int, default=60, help="Mute duration in minutes.")
    p_mute.add_argument("--reason", default="quiet-hours", help="Audit reason.")

    sub.add_parser("verify", parents=[common], help="Verify detector determinism and JSON-LD integrity digest.")
    sub.add_parser("export", parents=[common], help="Export incidents in JSON-LD, HTML, Markdown, or JSON.")
    sub.add_parser("mcp", parents=[common], help="Run stdio MCP 2026 JSON-RPC 2.0 server.")

    p_inst = sub.add_parser("install-host", parents=[common], help="Print host integration config.")
    p_inst.add_argument("host", choices=["claude", "antigravity", "codex"], help="Target host platform.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    defaults = {
        "config": None,
        "output": None,
        "format": "text",
        "verbose": False,
        "quiet": False,
        "dry_run": False,
        "no_color": False,
        "db": None,
    }
    args = parser.parse_args(argv)
    for k, v in defaults.items():
        if not hasattr(args, k):
            setattr(args, k, v)

    try:
        cfg = _load_config(args.config)
        dispatch = {
            "doctor": _cmd_doctor,
            "demo": _cmd_demo,
            "inspect": _cmd_inspect,
            "connect": _cmd_connect,
            "baseline": _cmd_baseline,
            "watch": _cmd_watch,
            "explain": _cmd_explain,
            "feedback": _cmd_feedback,
            "replay": _cmd_replay,
            "mute": _cmd_mute,
            "verify": _cmd_verify,
            "export": _cmd_export,
            "install-host": _cmd_install_host,
        }
        if args.command == "mcp":
            return run_stdio_server()
        return dispatch[args.command](args, cfg)
    except (PolicyViolationError, FileNotFoundError, ValueError) as exc:
        sys.stderr.write(f"sixth error: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
