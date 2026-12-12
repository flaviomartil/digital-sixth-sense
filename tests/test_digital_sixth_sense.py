"""Comprehensive unit tests for Digital Sixth Sense (stdlib unittest only)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from digital_sixth_sense import __version__
from digital_sixth_sense.cli import main as cli_main
from digital_sixth_sense.engine import (
    adjudicate_hyperedges,
    align_telemetry_streams,
    compute_baselines,
    evaluate_mamdani_fuzzy,
    generate_demo_telemetry,
    replay_evaluation,
    run_stream_detectors,
)
from digital_sixth_sense.mcp_server import handle_jsonrpc_request
from digital_sixth_sense.policy import (
    PolicyViolationError,
    create_action_intent,
    resolve_safe_path,
    validate_telemetry_record,
    verify_action_intent,
)
from digital_sixth_sense.reports import render_html_dossier
from digital_sixth_sense.storage import SixthStorage, build_jsonld_bundle


class TestDigitalSixthSense(unittest.TestCase):
    def test_alignment_tracks_missing_telemetry(self) -> None:
        events = generate_demo_telemetry(seed=42, buckets=36)
        aligned = align_telemetry_streams(events, bucket_seconds=60.0)
        billing = [b for b in aligned if b.service == "billing-sync"]
        missing = [b for b in billing if b.status == "MISSING_TELEMETRY"]
        self.assertEqual(len(billing), 36)
        self.assertEqual(len(missing), 8)
        self.assertTrue(all(b.value is None for b in missing))

    def test_policy_blocks_surveillance_and_path_escape(self) -> None:
        with self.assertRaises(PolicyViolationError):
            validate_telemetry_record({"service": "gw", "keystrokes": 120})
        with self.assertRaises(PolicyViolationError):
            validate_telemetry_record({"service": "gw", "metadata": {"employee_id": "u123"}})
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PolicyViolationError):
                resolve_safe_path(tmp, "../../outside.txt")

    def test_action_intent_digest_binding(self) -> None:
        payload = {"a": 1, "b": "ok"}
        intent = create_action_intent("mute", "echo-cluster", payload)
        verify_action_intent(intent, payload)
        with self.assertRaises(PolicyViolationError):
            verify_action_intent(intent, {"a": 2, "b": "tampered"})

    def test_detectors_catch_subtle_creep_and_discount_echoes(self) -> None:
        events = generate_demo_telemetry(seed=42, buckets=36)
        aligned = align_telemetry_streams(events)
        baselines = compute_baselines(aligned)
        readings = run_stream_detectors(aligned, baselines)
        verdicts = adjudicate_hyperedges(readings)
        by_edge = {v.hyperedge: v for v in verdicts}

        checkout = by_edge["checkout-pipeline"]
        self.assertIn(checkout.verdict, ("ELEVATED", "URGENT"))
        self.assertEqual(checkout.hysteresis_state, "ARMED")
        self.assertTrue(all(not r.static_threshold_tripped for r in checkout.contributing_streams))
        self.assertTrue(any(r.adwin_drift for r in checkout.contributing_streams))

        echo = by_edge["echo-cluster"]
        self.assertGreater(echo.raw_votes, echo.effective_votes)
        self.assertGreater(echo.duplicate_discount_saved, 0.4)
        self.assertIn(echo.verdict, ("QUIET", "WHISPER"))

    def test_mamdani_hard_safety_gates(self) -> None:
        blind = evaluate_mamdani_fuzzy(0.2, 0.2, 0.2, missing_ratio=0.75, max_abs_mad_z=1.0)
        self.assertEqual(blind.verdict, "TELEMETRY_BLIND_SPOT")

        hard = evaluate_mamdani_fuzzy(0.2, 0.2, 0.2, missing_ratio=0.0, max_abs_mad_z=28.0)
        self.assertEqual(hard.verdict, "CRITICAL_HARD_GATE")

    def test_sqlite_wal_and_jsonld_export(self) -> None:
        events = generate_demo_telemetry(seed=42, buckets=36)
        aligned = align_telemetry_streams(events)
        baselines = compute_baselines(aligned)
        verdicts = adjudicate_hyperedges(run_stream_detectors(aligned, baselines))

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sixth.db"
            store = SixthStorage(db_path)
            intent = create_action_intent("ingest", str(db_path), [e.to_dict() for e in events])
            count = store.insert_events(events, intent)
            self.assertEqual(count, len(events))
            self.assertEqual(len(store.load_events()), len(events))

            v_intent = create_action_intent("verdicts", str(db_path), [v.to_dict() for v in verdicts])
            store.save_incidents(verdicts, v_intent)
            self.assertEqual(len(store.list_incidents()), len(verdicts))
            self.assertEqual(store.audit_count(), 2)

        bundle = build_jsonld_bundle(verdicts)
        self.assertEqual(bundle["@type"], "sixth:TelemetryDossier")
        self.assertEqual(len(bundle["sixth:integrityDigest"]), 64)

    def test_replay_and_html_dossier(self) -> None:
        events = generate_demo_telemetry(seed=42, buckets=36)
        summary = replay_evaluation(events)
        self.assertGreater(summary.true_positives, 0)
        self.assertEqual(summary.false_positives, 0)
        self.assertGreater(summary.early_lead_buckets, 0.0)

        aligned = align_telemetry_streams(events)
        verdicts = adjudicate_hyperedges(run_stream_detectors(aligned, compute_baselines(aligned)))
        html_doc = render_html_dossier(verdicts)
        self.assertIn("Fuzzy Court Dossier", html_doc)
        self.assertIn("checkout-pipeline", html_doc)
        self.assertIn("<svg", html_doc)

    def test_cli_and_mcp_jsonrpc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            old_cwd = Path.cwd()
            try:
                import os

                os.chdir(tmp)
                rc = cli_main(["--no-color", "doctor"])
                self.assertEqual(rc, 0)
                rc2 = cli_main(["--dry-run", "demo", "--format", "html", "--output", "dossier.html"])
                self.assertEqual(rc2, 0)
                self.assertTrue((Path(tmp) / "dossier.html").exists())
                rc3 = cli_main(["verify"])
                self.assertEqual(rc3, 0)
            finally:
                os.chdir(old_cwd)

        init_resp = handle_jsonrpc_request(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}
        )
        self.assertIsNotNone(init_resp)
        assert init_resp is not None
        self.assertEqual(init_resp["result"]["serverInfo"]["version"], __version__)

        tools_resp = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert tools_resp is not None
        names = [t["name"] for t in tools_resp["result"]["tools"]]
        self.assertIn("sixth_demo", names)
        self.assertIn("sixth_watch", names)

        call_resp = handle_jsonrpc_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "sixth_verify", "arguments": {"seed": 42}},
            }
        )
        assert call_resp is not None
        parsed = json.loads(call_resp["result"]["content"][0]["text"])
        self.assertTrue(parsed["deterministic"])


if __name__ == "__main__":
    unittest.main()
