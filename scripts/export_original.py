#!/usr/bin/env python3
"""Compile contracts/original/MysteryToken.sol and export raw bytecode artifacts."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from validator.grading import load_or_export_original


def main() -> int:
    original = load_or_export_original(force_recompile=True)
    print(f"creation bytecode: {len(original.creation_bytecode)} hex chars")
    print(f"deployed bytecode: {len(original.deployed_bytecode)} hex chars")
    print(f"ABI entries: {len(original.abi)}")
    print(f"external selectors: {len(original.selectors)}")
    for sel, sig in sorted(original.selectors.items()):
        print(f"  {sel}  {sig}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
