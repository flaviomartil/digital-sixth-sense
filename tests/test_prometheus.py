"""Verify Prometheus text import, counter normalization, and CLI integration."""

from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from digital_sixth_sense.cli import main
from digital_sixth_sense.engine import load_telemetry_file
from digital_sixth_sense.policy import PolicyViolationError
from digital_sixth_sense.storage import SixthStorage


class PrometheusSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "snapshot.prom"

    def write(self, text: str) -> None:
        self.source.write_text(text, encoding="utf-8")

    def test_gauges_decode_labels_and_keep_series_distinct(self) -> None:
        self.write(
            '# HELP queue_depth Current depth\n# TYPE queue_depth gauge\n'
            r'queue_depth{service="checkout",instance="node:80",hyperedge="orders",queue="a\",b"} 2.5 1500'
            '\nqueue_depth{service="checkout",instance="node:80",queue="b"} -3e-1 2000\n'
            'queue_depth{service="checkout",instance="node:80",queue="c"} NaN 2000\n'
        )
        first, second = load_telemetry_file(self.source)
        self.assertEqual((first.timestamp, first.value, first.hyperedge), (1.5, 2.5, "orders"))
        self.assertEqual((second.timestamp, second.value, second.hyperedge), (2, -0.3, "checkout"))
        self.assertNotEqual(first.sensor_id, second.sensor_id)

    def test_counter_rate_uses_elapsed_time_and_treats_a_drop_as_a_reset(self) -> None:
        self.write(
            '# TYPE requests_total counter\n'
            'requests_total{job="api",pod="a"} 10 1000\n'
            'requests_total{job="api",pod="b"} 100 2000\n'
            'requests_total{job="api",pod="a"} 14 3000\n'
            'requests_total{job="api",pod="a"} 3 4000\n'
            'requests_total{job="api",pod="a"} 5\n'
        )
        events = load_telemetry_file(self.source)
        self.assertEqual([e.value for e in events if e.metric.endswith(".delta")], [4, 3])
        self.assertEqual([e.value for e in events if e.metric.endswith(".rate")], [2, 3])
        self.assertEqual(sum(e.metric == "requests_total" for e in events), 5)

    def test_policy_still_rejects_forbidden_labels(self) -> None:
        self.write('queue_depth{employee_id="sample"} 1\n')
        with self.assertRaisesRegex(PolicyViolationError, "snapshot.prom, line 1"):
            load_telemetry_file(self.source)

    def test_cli_can_connect_and_watch_a_snapshot(self) -> None:
        self.write("# TYPE queue_depth gauge\nqueue_depth 1\n")
        output = io.StringIO()
        with patch("digital_sixth_sense.cli.Path.cwd", return_value=self.root), redirect_stdout(output):
            self.assertEqual(main(["connect", self.source.name, "--db", "test.sqlite"]), 0)
            self.assertEqual(main(["watch", "--source", self.source.name, "--db", "test.sqlite", "--dry-run"]), 0)
        events = SixthStorage(self.root / "test.sqlite").load_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].timestamp, self.source.stat().st_mtime)


if __name__ == "__main__":
    unittest.main()
