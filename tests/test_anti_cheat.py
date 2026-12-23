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
