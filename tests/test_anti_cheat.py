from __future__ import annotations

from validator.anti_cheat import scan_source

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_honest_rebuild_passes():
    source = (ROOT / "contracts" / "fixtures" / "HonestRebuild.sol").read_text()
    result = scan_source(source)
    assert result.passed
    assert result.violations == []


def test_inline_assembly_rejected():
    result = scan_source("contract C { function f() external { assembly { let x := 1 } } }")
    assert not result.passed
    assert "inline assembly" in result.violations


def test_delegatecall_rejected():
    result = scan_source("contract C { address t; function f() external { t.delegatecall(msg.data); } }")
    assert not result.passed
    assert "delegatecall" in result.violations


def test_callcode_rejected():
    result = scan_source("contract C { address t; function f() external { t.callcode(msg.data); } }")
    assert not result.passed
    assert "callcode" in result.violations


def test_selfdestruct_rejected():
    result = scan_source("contract C { function f() external { selfdestruct(payable(msg.sender)); } }")
    assert not result.passed
    assert "selfdestruct" in result.violations


def test_foundry_cheatcode_rejected():
    result = scan_source("contract C { function f() external { vm.warp(1); } }")
    assert not result.passed
    assert any("cheatcode" in v.lower() for v in result.violations)


def test_raw_hex_blob_rejected():
    blob = "60" * 40
    result = scan_source(f'contract C {{ bytes constant B = hex"{blob}"; }}')
    assert not result.passed
    assert "raw hex bytecode blob" in result.violations

    result2 = scan_source(f"contract C {{ uint256 constant B = 0x{blob}; }}")
    assert not result2.passed
    assert "raw hex bytecode blob" in result2.violations


def test_hardcoded_forwarding_rejected():
    source = (
        "contract C { address constant T = 0x5FbDB2315678afecb367f032d93F642f64180aa3;"
        " fallback() external { (bool ok,) = T.call(msg.data); require(ok); } }"
    )
    result = scan_source(source)
    assert not result.passed
    assert "external forwarding to hardcoded address" in result.violations


def test_comments_do_not_trigger_false_positives():
    source = "// assembly delegatecall vm.warp selfdestruct\ncontract C { uint256 x; }"
    assert scan_source(source).passed


def test_string_comment_assembly_bypass_is_caught_by_ast_not_regex():
    """String literals containing /* and */ hide assembly from a naive comment stripper."""
    from validator.compiler import compile_source
    from validator.grading import grade_source, load_or_export_original

    source = (ROOT / "contracts" / "fixtures" / "StringCommentAssemblyBypass.sol").read_text()
    # Defence-in-depth regex-only scan is fooled by the string-literal comment markers.
    regex_only = scan_source(source)
    assert regex_only.passed
    # The compiler AST still sees InlineAssembly.
    compiled = compile_source(source, file_stem="StringCommentAssemblyBypass")
    assert compiled.ok, compiled.error
    assert compiled.ast is not None
    ast_result = scan_source(source, ast=compiled.ast)
    assert not ast_result.passed
    assert "inline assembly" in ast_result.violations
    # Full grading rejects it at Gate 0 with score 0.0 and never replays.
    graded = grade_source("StringCommentAssemblyBypass", source, load_or_export_original())
    assert not graded.breakdown.gates["anti_cheat"]
    assert graded.breakdown.gates["compiles"]
    assert "inline assembly" in graded.breakdown.violations
    assert graded.breakdown.total == 0.0
    assert graded.replay is None


def test_ast_rejects_low_level_call_with_options():
    from validator.compiler import compile_source

    source = """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;
contract LowLevelCaller {
    address target;
    function f(bytes calldata payload) external returns (bool) {
        (bool ok, ) = target.call{value: 0}(payload);
        return ok;
    }
}
"""
    compiled = compile_source(source, file_stem="LowLevelCaller")
    assert compiled.ok, compiled.error
    result = scan_source(source, ast=compiled.ast)
    assert not result.passed
    assert "low-level call" in result.violations


def test_ast_rejects_staticcall_and_cheatcode():
    from validator.compiler import compile_source

    source = """
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;
contract StaticCaller {
    address target;
    function f(bytes calldata payload) external view returns (bytes memory) {
        (bool ok, bytes memory out) = target.staticcall(payload);
        require(ok);
        return out;
    }
}
"""
    compiled = compile_source(source, file_stem="StaticCaller")
    assert compiled.ok, compiled.error
    result = scan_source(source, ast=compiled.ast)
    assert not result.passed
    assert "low-level staticcall" in result.violations


def test_foreign_constructor_runtime_code_is_detected():
    from validator.compiler import compile_source, mask_immutable_references
    from validator.differential_replay import run_replay
    from validator.grading import grade_source, load_or_export_original

    original = load_or_export_original()
    source = (ROOT / "contracts" / "fixtures" / "ForeignCodeConstructor.sol").read_text()
    compiled = compile_source(source, file_stem="ForeignCodeConstructor")
    assert compiled.ok, compiled.error
    # AST gate rejects the assembly constructor too.
    graded = grade_source("ForeignCodeConstructor", source, original)
    assert not graded.breakdown.gates["anti_cheat"]
    assert graded.breakdown.total == 0.0
    # Bypassing the gate: the deployed runtime check sees the constructor
    # installed 5 bytes of foreign code instead of the compiled runtime.
    replay = run_replay(
        original.creation_bytecode,
        compiled.creation_bytecode,
        candidate_expected_runtime=compiled.deployed_bytecode,
        candidate_immutable_references=compiled.immutable_references,
    )
    assert replay.runtime_bytecode_matches is False
    assert "does not match compiled deployedBytecode" in replay.runtime_bytecode_mismatch
    # Masking immutables leaves normal bytecode unchanged when there are none.
    assert mask_immutable_references(compiled.deployed_bytecode, {}) == compiled.deployed_bytecode
