"""Shared helpers for the real-contracts benchmark (v1).

Fetches verified source, ABI, compiler settings and on-chain creation bytecode
from Sourcify's public API (no API key). Nothing here is used by the live
validator.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BENCH_DIR = PROJECT_ROOT / "benchmarks" / "real_contracts_v1"
SOURCIFY = "https://sourcify.dev/server/v2"
REPO_URL = "https://repo.sourcify.dev"

CHAIN_NAMES = {
    1: "Ethereum",
    10: "Optimism",
    56: "BNB Smart Chain",
    100: "Gnosis",
    137: "Polygon",
    8453: "Base",
    42161: "Arbitrum One",
    43114: "Avalanche C-Chain",
}


def http_json(url: str, tries: int = 4) -> dict:
    err: Exception | None = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "glassbox-real-contracts/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.load(resp)
        except Exception as exc:  # network retry
            err = exc
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"GET {url} failed: {err}")


def fetch_contract(chain_id: int, address: str) -> dict:
    """Return Sourcify's full record (sources, abi, compilation, creation bytecode)."""
    return http_json(f"{SOURCIFY}/contract/{chain_id}/{address}?fields=all")


def source_link(chain_id: int, address: str) -> str:
    return f"{REPO_URL}/{chain_id}/{address}"


_IMPORT_RE = re.compile(r'^\s*import\s+[^;]*?["\']([^"\']+)["\']\s*;', re.M)
_SPDX_RE = re.compile(r"^\s*//\s*SPDX-License-Identifier:[^\n]*\n?", re.M)


def _resolve(importer: str, target: str, paths: set[str]) -> str:
    if target.startswith("."):
        base = importer.rsplit("/", 1)[0] if "/" in importer else ""
        parts = (base.split("/") if base else []) + target.split("/")
        out: list[str] = []
        for p in parts:
            if p in ("", "."):
                continue
            if p == "..":
                if out:
                    out.pop()
                continue
            out.append(p)
        cand = "/".join(out)
    else:
        cand = target
    if cand in paths:
        return cand

    def norm(p: str) -> str:
        return re.sub(r"/+", "/", p)

    for p in paths:  # remapped or URL-style paths (e.g. @openzeppelin/..., https://github.com/...)
        if norm(p) == norm(cand) or norm(p).endswith("/" + norm(cand)):
            return p
    raise ValueError(f"cannot resolve import {target!r} from {importer!r}")


def flatten(sources: dict[str, str], entry: str) -> str:
    """Flatten a multi-file verified source into one file.

    Only import lines and duplicate SPDX lines are removed; every other line of
    every reachable file is kept verbatim, files in dependency order.
    """
    paths = set(sources)
    order: list[str] = []
    seen: set[str] = set()

    def visit(path: str) -> None:
        if path in seen:
            return
        seen.add(path)
        text = sources[path]
        for m in _IMPORT_RE.finditer(text):
            if re.search(r"\bas\b", m.group(0)) and "{" not in m.group(0):
                raise ValueError(f"aliased import not supported: {m.group(0).strip()}")
            visit(_resolve(path, m.group(1), paths))
        order.append(path)

    visit(entry)
    spdx = _SPDX_RE.search(sources[entry])
    header = spdx.group(0).strip() if spdx else "// SPDX-License-Identifier: UNLICENSED"
    chunks = [header, f"// Flattened from Sourcify-verified sources; entry {entry}"]
    for path in order:
        body = _IMPORT_RE.sub("", sources[path])
        body = _SPDX_RE.sub("", body)
        chunks.append(f"\n// ---- file: {path} ----\n" + body.strip() + "\n")
    return "\n".join(chunks)
