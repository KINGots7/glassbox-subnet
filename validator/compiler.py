"""Compile candidate Solidity with Foundry (solc 0.8.20, pinned).

Also returns the compiler AST (via ``forge build --ast``) and the deployed
bytecode's ``immutableReferences`` so the anti-cheat gate can inspect the AST
rather than only regex-matching source text, and so the validator can compare
the on-chain deployed runtime bytecode against the compiled artifact while
masking immutable slots.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

SOLC_VERSION = "0.8.20"


def foundry_bin(name: str) -> str:
    """Locate a Foundry binary (forge/cast/anvil).

    Prefer ~/.foundry/bin explicitly: unrelated tools named ``forge`` (for
    example the Atlassian Forge CLI) can shadow Foundry on PATH.
    """
    candidate = Path.home() / ".foundry" / "bin" / name
    if candidate.exists():
        return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Foundry binary {name!r} not found in ~/.foundry/bin or on PATH")


def foundry_env() -> dict[str, str]:
    env = os.environ.copy()
    bin_dir = str(Path(foundry_bin("forge")).parent)
    env["PATH"] = bin_dir + os.pathsep + env.get("PATH", "")
    return env


@dataclass
class CompileResult:
    ok: bool
    contract_name: str | None = None
    abi: list = field(default_factory=list)
    creation_bytecode: str = ""
    deployed_bytecode: str = ""
    error: str = ""
    ast: dict | None = None
    immutable_references: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "contract_name": self.contract_name,
            "abi": self.abi,
            "creation_bytecode_bytes": len(self.creation_bytecode) // 2,
            "deployed_bytecode_bytes": len(self.deployed_bytecode) // 2,
            "has_ast": self.ast is not None,
            "immutable_references": self.immutable_references,
            "error": self.error,
        }


_FOUNDRY_TOML = f"""[profile.default]
src = "src"
out = "out"
libs = []
solc_version = "{SOLC_VERSION}"
optimizer = true
optimizer_runs = 200
offline = true
"""


def _contract_candidates(source: str) -> list[str]:
    names = re.findall(r"\b(?:contract|library)\s+([A-Za-z_][A-Za-z0-9_]*)", source)
    # Interfaces have no bytecode; skip them.
    iface = set(re.findall(r"\binterface\s+([A-Za-z_][A-Za-z0-9_]*)", source))
    return [n for n in names if n not in iface]


def strip_hex_prefix(value: str) -> str:
    value = str(value or "").strip()
    return value[2:] if value.lower().startswith("0x") else value


def mask_immutable_references(bytecode_hex: str, immutable_references: dict | None) -> str:
    """Return lowercase hex bytecode with immutable byte ranges zeroed out.

    ``immutableReferences`` maps AST node id -> list of ``{"start", "length"}``
    byte ranges in the deployed bytecode. Forge leaves those bytes as zero in
    the compiled artifact, while the deployed contract has the constructor
    values there, so both sides are masked before comparison.
    """
    body = strip_hex_prefix(bytecode_hex).lower()
    if not immutable_references:
        return body
    try:
        data = bytearray.fromhex(body)
    except ValueError:
        return body
    for entries in immutable_references.values():
        for entry in entries or []:
            try:
                start = int(entry.get("start", 0))
                length = int(entry.get("length", 0))
            except (TypeError, ValueError):
                continue
            if start < 0 or length <= 0 or start + length > len(data):
                continue
            data[start : start + length] = b"\x00" * length
    return bytes(data).hex()


def compile_source(source: str, file_stem: str = "Candidate") -> CompileResult:
    """Compile a single Solidity source file in a throwaway Foundry project.

    Uses the pinned solc version from the local Foundry cache; passes
    ``--offline`` so grading never touches the network. ``--ast`` makes forge
    embed the solc AST JSON in each artifact.
    """
    safe_stem = re.sub(r"[^A-Za-z0-9_]", "_", file_stem) or "Candidate"
    tmpdir = Path(tempfile.mkdtemp(prefix="glassbox-compile-"))
    try:
        src_dir = tmpdir / "src"
        src_dir.mkdir(parents=True)
        (tmpdir / "foundry.toml").write_text(_FOUNDRY_TOML, encoding="utf-8")
        source_file = src_dir / f"{safe_stem}.sol"
        source_file.write_text(source, encoding="utf-8")

        proc = subprocess.run(
            [foundry_bin("forge"), "build", "--no-lint", "--ast"],
            capture_output=True,
            text=True,
            timeout=180,
            env=foundry_env(),
            cwd=str(tmpdir),
        )
        if proc.returncode != 0:
            msg = (proc.stderr or proc.stdout or "forge build failed").strip()
            return CompileResult(ok=False, error=msg[-4000:])

        out_dir = tmpdir / "out" / f"{safe_stem}.sol"
        if not out_dir.is_dir():
            return CompileResult(ok=False, error="forge produced no output artifact")

        candidates = _contract_candidates(source)
        preferred: list[str] = []
        if safe_stem in candidates:
            preferred.append(safe_stem)
        preferred.extend(c for c in candidates if c not in preferred)

        for name in preferred:
            artifact_path = out_dir / f"{name}.json"
            if not artifact_path.exists():
                continue
            artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
            bytecode_obj = artifact.get("bytecode", {})
            creation = bytecode_obj.get("object", "") if isinstance(bytecode_obj, dict) else ""
            creation = strip_hex_prefix(creation)
            if not creation or set(creation) <= {"0"}:
                continue
            deployed_obj = artifact.get("deployedBytecode", {})
            deployed = deployed_obj.get("object", "") if isinstance(deployed_obj, dict) else ""
            deployed = strip_hex_prefix(deployed)
            immutables = (
                deployed_obj.get("immutableReferences", {})
                if isinstance(deployed_obj, dict)
                else {}
            )
            return CompileResult(
                ok=True,
                contract_name=name,
                abi=artifact.get("abi", []),
                creation_bytecode=creation,
                deployed_bytecode=deployed,
                ast=artifact.get("ast"),
                immutable_references=dict(immutables or {}),
            )

        return CompileResult(ok=False, error="no deployable contract found in source")
    except subprocess.TimeoutExpired:
        return CompileResult(ok=False, error="forge build timed out")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
