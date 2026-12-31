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

# Task difficulty tiers (v0.7.0). ``standard`` is the v0.6.3 behaviour and the
# default everywhere. ``hard`` compiles ONLY the private original task contract
# with ``via_ir = true`` and ``revert_strings = "strip"`` so the public
# bytecode carries no revert-reason strings and uses the IR dispatcher/layout;
# miner rebuilds are always compiled with the standard settings. Grading
# compares revert vs non-revert plus state/return data of successful calls,
# never revert-reason bytes, so stripping them does not change what a correct
# rebuild must reproduce.
DIFFICULTY_STANDARD = "standard"
DIFFICULTY_HARD = "hard"
DIFFICULTIES = (DIFFICULTY_STANDARD, DIFFICULTY_HARD)
DEFAULT_DIFFICULTY = DIFFICULTY_STANDARD


def normalise_difficulty(value) -> str:
    """Return a validated difficulty name; ``None``/missing means standard.

    Old audit/benchmark files without a ``difficulty`` field read as
    ``standard``.
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_DIFFICULTY
    name = str(value).strip().lower()
    if name not in DIFFICULTIES:
        raise ValueError(f"unknown difficulty {value!r} (expected one of {', '.join(DIFFICULTIES)})")
    return name


def original_compile_settings(difficulty: str | None = DEFAULT_DIFFICULTY) -> dict:
    """Solc settings used to compile the ORIGINAL task contract for a tier."""
    name = normalise_difficulty(difficulty)
    settings = {
        "solc_version": SOLC_VERSION,
        "optimizer": True,
        "optimizer_runs": 200,
        "via_ir": False,
        "revert_strings": "default",
    }
    if name == DIFFICULTY_HARD:
        settings.update({"via_ir": True, "revert_strings": "strip"})
    return settings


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
    # Compiler settings actually used ({"via_ir", "revert_strings", ...}) and
    # the solc metadata settings reported by the artifact (e.g. ``viaIR``).
    settings: dict = field(default_factory=dict)
    metadata_settings: dict = field(default_factory=dict)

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


def select_main_contract(deployable: list[str], ast: dict | None, stem: str = "") -> str | None:
    """Pick the contract to deploy from one source file.

    ``deployable`` holds the names with bytecode, in source order. A contract
    that another contract in the file inherits from is a building block (for
    example a non-abstract ``ERC20`` base), not the answer, so it is never
    picked while the contract that extends it is available. The same goes for
    libraries. Among what is left:

    1. the contract named like the file (``stem``), if there is one;
    2. otherwise contracts whose constructor takes no arguments, because the
       grader deploys without any;
    3. otherwise all of them; and the last one in the file wins.

    A file with one deployable contract always gives that contract. Without a
    usable AST the first name is returned, as before v0.8.2.
    """
    if not deployable:
        return None
    if len(deployable) == 1:
        return deployable[0]
    nodes = [
        n
        for n in ((ast or {}).get("nodes") or [])
        if isinstance(n, dict) and n.get("nodeType") == "ContractDefinition"
    ]
    if not nodes:
        return stem if stem in deployable else deployable[0]

    inherited: set = set()
    needs_args: set[str] = set()
    kinds: dict[str, str] = {}
    ids: dict[str, object] = {}
    for node in nodes:
        name = node.get("name")
        ids[name] = node.get("id")
        kinds[name] = node.get("contractKind", "contract")
        inherited.update(i for i in node.get("linearizedBaseContracts") or [] if i != node.get("id"))
        for member in node.get("nodes") or []:
            if member.get("nodeType") == "FunctionDefinition" and member.get("kind") == "constructor":
                if (member.get("parameters") or {}).get("parameters"):
                    needs_args.add(name)

    mains = [
        n for n in deployable if kinds.get(n) == "contract" and ids.get(n) not in inherited
    ]
    if not mains:
        return stem if stem in deployable else deployable[0]
    if stem in mains:
        return stem
    no_args = [n for n in mains if n not in needs_args]
    return (no_args or mains)[-1]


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


def _foundry_toml(*, via_ir: bool = False, revert_strings: str | None = None) -> str:
    """Foundry profile; with default arguments exactly the v0.6.3 profile."""
    text = _FOUNDRY_TOML
    if via_ir:
        text += "via_ir = true\n"
    if revert_strings and revert_strings != "default":
        if revert_strings not in ("strip", "debug", "verboseDebug"):
            raise ValueError(f"unsupported revert_strings setting {revert_strings!r}")
        text += f'revert_strings = "{revert_strings}"\n'
    return text


def _artifact_metadata_settings(artifact: dict) -> dict:
    meta = artifact.get("metadata")
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except ValueError:
            return {}
    if not isinstance(meta, dict):
        return {}
    settings = meta.get("settings")
    return dict(settings) if isinstance(settings, dict) else {}


def compile_source(
    source: str,
    file_stem: str = "Candidate",
    *,
    via_ir: bool = False,
    revert_strings: str | None = None,
) -> CompileResult:
    """Compile a single Solidity source file in a throwaway Foundry project.

    Uses the pinned solc version from the local Foundry cache; passes
    ``--offline`` so grading never touches the network. ``--ast`` makes forge
    embed the solc AST JSON in each artifact.

    ``via_ir`` / ``revert_strings`` are used only for the original task
    contract in ``--difficulty hard``; miner rebuilds are always compiled with
    the defaults (the unchanged v0.6.3 profile).
    """
    from .anti_cheat import has_import

    if has_import(source):
        # Refuse before forge runs, so it never opens another file on disk.
        return CompileResult(ok=False, error="import statements are not allowed")

    profile = _foundry_toml(via_ir=via_ir, revert_strings=revert_strings)
    used_settings = {
        "solc_version": SOLC_VERSION,
        "optimizer": True,
        "optimizer_runs": 200,
        "via_ir": bool(via_ir),
        "revert_strings": revert_strings or "default",
    }
    safe_stem = re.sub(r"[^A-Za-z0-9_]", "_", file_stem) or "Candidate"
    tmpdir = Path(tempfile.mkdtemp(prefix="glassbox-compile-"))
    try:
        src_dir = tmpdir / "src"
        src_dir.mkdir(parents=True)
        (tmpdir / "foundry.toml").write_text(profile, encoding="utf-8")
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

        # Every deployable artifact, in source order.
        artifacts: dict[str, dict] = {}
        for name in _contract_candidates(source):
            artifact_path = out_dir / f"{name}.json"
            if name in artifacts or not artifact_path.exists():
                continue
            artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
            bytecode_obj = artifact.get("bytecode", {})
            creation = bytecode_obj.get("object", "") if isinstance(bytecode_obj, dict) else ""
            creation = strip_hex_prefix(creation)
            if not creation or set(creation) <= {"0"}:
                continue
            artifacts[name] = artifact

        ast = next((a.get("ast") for a in artifacts.values() if a.get("ast")), None)
        name = select_main_contract(list(artifacts), ast, safe_stem)
        if name is not None:
            artifact = artifacts[name]
            creation = strip_hex_prefix(artifact["bytecode"]["object"])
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
                settings=used_settings,
                metadata_settings=_artifact_metadata_settings(artifact),
            )

        return CompileResult(ok=False, error="no deployable contract found in source")
    except subprocess.TimeoutExpired:
        return CompileResult(ok=False, error="forge build timed out")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def compile_original(source: str, file_stem: str, difficulty: str | None = DEFAULT_DIFFICULTY) -> CompileResult:
    """Compile the private ORIGINAL task contract for a difficulty tier."""
    settings = original_compile_settings(difficulty)
    if not settings["via_ir"] and settings["revert_strings"] == "default":
        # Standard: byte-for-byte the v0.6.3 call.
        return compile_source(source, file_stem=file_stem)
    return compile_source(
        source,
        file_stem=file_stem,
        via_ir=settings["via_ir"],
        revert_strings=settings["revert_strings"],
    )
