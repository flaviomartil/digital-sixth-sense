#!/usr/bin/env python3
"""Reusable helper script to run Digital Sixth Sense on a local telemetry file."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from digital_sixth_sense.cli import main  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(main(["--dry-run", "demo", "--format", "text"]))
    raise SystemExit(main(["--dry-run", "watch", "--source", sys.argv[1], "--format", "json"]))
