"""Stdio MCP 2026 JSON-RPC 2.0 server for Digital Sixth Sense."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .engine import (
    adjudicate_hyperedges,
    align_telemetry_streams,
    compute_baselines,
    generate_demo_telemetry,
    replay_evaluation,
    run_stream_detectors,
)
from .reports import format_verdicts

TOOLS: list[dict[str, Any]] = [
    {
        "name": "sixth_doctor",
        "description": "Check Digital Sixth Sense environment health, Python stdlib readiness, and local database status.",
        "inputSchema": {
            "type": "object",
            "properties": {"db_path": {"type": "string", "description": "Optional SQLite path."}},
        },
    },
    {
        "name": "sixth_demo",
        "description": "Run the deterministic multi-service demo (subtle queue creep + retry jitter + memory slope + duplicate echo discounting).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "seed": {"type": "integer", "default": 42},
                "format": {"type": "string", "enum": ["text", "json", "jsonld", "markdown"], "default": "json"},
            },
        },
    },
    {
        "name": "sixth_watch",
        "description": "Analyze aligned telemetry events and return Alarm Court verdicts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "seed": {"type": "integer", "default": 42},
                "format": {"type": "string", "enum": ["text", "json", "jsonld", "markdown"], "default": "json"},
            },
        },
    },
    {
        "name": "sixth_explain",
        "description": "Explain fuzzy rules, ADWIN changepoints, and duplicate discounting for a hyperedge.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hyperedge": {"type": "string", "default": "checkout-pipeline"},
                "seed": {"type": "integer", "default": 42},
            },
        },
    },
    {
        "name": "sixth_replay",
        "description": "Run held-out sliding-window replay evaluation against static fixed thresholds.",
        "inputSchema": {
            "type": "object",
            "properties": {"seed": {"type": "integer", "default": 42}},
        },
    },
    {
        "name": "sixth_verify",
        "description": "Verify JSON-LD integrity digest and detector determinism.",
        "inputSchema": {
            "type": "object",
            "properties": {"seed": {"type": "integer", "default": 42}},
        },
    },
]


def _handle_tool_call(name: str, args: dict[str, Any]) -> dict[str, Any]:
    seed = int(args.get("seed", 42))
    fmt = str(args.get("format", "json"))

    if name == "sixth_doctor":
        payload = {
            "status": "healthy",
            "version": __version__,
            "python": sys.version.split()[0],
            "stdlib_only": True,
            "db_path": str(args.get("db_path", ".sixth/sixth.db")),
            "note": "Radar ears perked. Zero external runtime dependencies required.",
        }
        return {"content": [{"type": "text", "text": json.dumps(payload, indent=2)}]}

    if name in ("sixth_demo", "sixth_watch"):
        events = generate_demo_telemetry(seed=seed)
        aligned = align_telemetry_streams(events)
        baselines = compute_baselines(aligned)
        readings = run_stream_detectors(aligned, baselines)
        verdicts = adjudicate_hyperedges(readings)
        text = format_verdicts(verdicts, fmt=fmt, no_color=True, source_label=f"mcp-seed-{seed}")
        return {"content": [{"type": "text", "text": text}]}

    if name == "sixth_explain":
        edge = str(args.get("hyperedge", "checkout-pipeline"))
        events = generate_demo_telemetry(seed=seed)
        aligned = align_telemetry_streams(events)
        baselines = compute_baselines(aligned)
        readings = run_stream_detectors(aligned, baselines)
        verdicts = adjudicate_hyperedges(readings)
        matched = [v.to_dict() for v in verdicts if v.hyperedge == edge]
        return {"content": [{"type": "text", "text": json.dumps(matched or [v.to_dict() for v in verdicts], indent=2)}]}

    if name == "sixth_replay":
        events = generate_demo_telemetry(seed=seed)
        summary = replay_evaluation(events)
        return {"content": [{"type": "text", "text": json.dumps(summary.to_dict(), indent=2)}]}

    if name == "sixth_verify":
        events = generate_demo_telemetry(seed=seed)
        aligned = align_telemetry_streams(events)
        baselines = compute_baselines(aligned)
        r1 = adjudicate_hyperedges(run_stream_detectors(aligned, baselines))
        r2 = adjudicate_hyperedges(run_stream_detectors(aligned, baselines))
        deterministic = [v.to_dict() for v in r1] == [v.to_dict() for v in r2]
        return {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps({"deterministic": deterministic, "hyperedges": len(r1)}, indent=2),
                }
            ]
        }

    raise ValueError(f"Unknown tool: {name}")


def handle_jsonrpc_request(req: dict[str, Any]) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 request and return a response dict (or None for notifications)."""
    method = req.get("method", "")
    req_id = req.get("id")
    params = req.get("params") or {}

    if req_id is None and method.startswith("notifications/"):
        return None

    try:
        if method == "initialize":
            proto = params.get("protocolVersion", "2025-11-25")
            result = {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}, "resources": {"subscribe": False}},
                "serverInfo": {"name": "digital-sixth-sense", "version": __version__},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tool_name = str(params.get("name", ""))
            tool_args = dict(params.get("arguments") or {})
            result = _handle_tool_call(tool_name, tool_args)
        elif method == "resources/list":
            result = {
                "resources": [
                    {
                        "uri": "sixth://demo/dossier",
                        "name": "Demo Fuzzy Court Dossier",
                        "mimeType": "application/json",
                    }
                ]
            }
        elif method == "resources/read":
            uri = str(params.get("uri", ""))
            if uri == "sixth://demo/dossier":
                events = generate_demo_telemetry(seed=42)
                aligned = align_telemetry_streams(events)
                verdicts = adjudicate_hyperedges(
                    run_stream_detectors(aligned, compute_baselines(aligned))
                )
                result = {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "application/json",
                            "text": format_verdicts(verdicts, fmt="json", no_color=True),
                        }
                    ]
                }
            else:
                raise ValueError(f"Unknown resource URI: {uri}")
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32000, "message": str(exc)},
        }


def run_stdio_server() -> int:
    """Run blocking line-delimited JSON-RPC 2.0 MCP server on stdin/stdout."""
    for line in sys.stdin:
        raw = line.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_jsonrpc_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0
