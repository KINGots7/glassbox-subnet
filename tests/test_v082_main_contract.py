"""v0.8.2: the grader deploys the answer, not a base contract it inherits from."""

import pytest

from validator.compiler import compile_source, select_main_contract

BASE = """
contract ERC20 {
    string public name;
    mapping(address => uint256) public balanceOf;
    constructor(string memory name_) { name = name_; balanceOf[msg.sender] = 1000; }
}
"""
TOKEN = """
contract PagaFinance is ERC20 {
    address public owner;
    constructor() ERC20("Paga") { owner = msg.sender; }
}
"""
LIBRARY = """
library SafeMath {
    function add(uint256 a, uint256 b) public pure returns (uint256) { return a + b; }
}
"""
HELPER = """
contract Helper {
    uint256 public x;
    constructor(uint256 x_) { x = x_; }
}
"""
HEAD = "// SPDX-License-Identifier: MIT\npragma solidity 0.8.20;\n"


def picked(source, stem="Candidate"):
    result = compile_source(HEAD + source, file_stem=stem)
    assert result.ok, result.error
    return result


def test_non_abstract_base_is_not_picked():
    result = picked(BASE + TOKEN)
    assert result.contract_name == "PagaFinance"
    assert "owner" in {e.get("name") for e in result.abi}


def test_library_first_is_not_picked():
    assert picked(LIBRARY + BASE + TOKEN).contract_name == "PagaFinance"


def test_file_name_does_not_select_a_base():
    assert picked(BASE + TOKEN, stem="ERC20").contract_name == "PagaFinance"


@pytest.mark.parametrize("source", [HELPER + BASE + TOKEN, BASE + TOKEN + HELPER])
def test_contract_needing_constructor_args_is_not_picked(source):
    assert picked(source).contract_name == "PagaFinance"


def test_single_contract_is_unchanged():
    assert picked("contract Only { uint256 public x = 1; }").contract_name == "Only"


def test_file_name_still_wins_between_unrelated_contracts():
    source = "contract A { uint256 public x = 1; }\ncontract B { uint256 public y = 2; }\n"
    assert picked(source, stem="A").contract_name == "A"
    assert picked(source).contract_name == "B"


def test_no_ast_falls_back_to_old_behaviour():
    assert select_main_contract(["ERC20", "Token"], None, "Candidate") == "ERC20"
    assert select_main_contract(["ERC20", "Token"], None, "Token") == "Token"
    assert select_main_contract([], None) is None
