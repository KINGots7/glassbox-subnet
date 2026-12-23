#!/usr/bin/env python3
"""Thin wrapper around ``glassbox benchmark-ai-miner``.

Usage:
    .venv/bin/python scripts/benchmark_ai_miner.py --rounds 10 --out artifacts/ai_benchmark
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from glassbox.cli import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main(["benchmark-ai-miner", *sys.argv[1:]]))
