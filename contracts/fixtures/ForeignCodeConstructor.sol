// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title Foreign-code constructor
/// @notice The constructor ignores its compiled runtime and returns a short
///         foreign runtime (an always-revert stub, 60006000fd) instead. The
///         deployed-runtime bytecode check must flag the mismatch between
///         eth_getCode and the compiled deployedBytecode.
contract ForeignCodeConstructor {
    string public name = "MysteryToken";
    string public symbol = "MYST";
    uint8 public decimals = 18;
    uint256 public totalSupply;
    address public owner;

    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    mapping(address => bool) public isFrozen;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event AccountFrozen(address indexed account, bool frozen);

    constructor() {
        owner = msg.sender;
        totalSupply = 1_000_000 * 10 ** 18;
        balanceOf[msg.sender] = totalSupply;
        assembly {
            // Store PUSH1 0 PUSH1 0 REVERT (5 bytes) at the end of the word
            // and return only those 5 bytes as this contract's runtime code.
            mstore(0, 0x60006000fd)
            return(27, 5)
        }
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        require(!isFrozen[msg.sender] && !isFrozen[to], "account frozen");
        require(balanceOf[msg.sender] >= amount, "insufficient balance");
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        emit Transfer(msg.sender, to, amount);
        return true;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        require(!isFrozen[from] && !isFrozen[to], "account frozen");
        require(balanceOf[from] >= amount, "insufficient balance");
        require(allowance[from][msg.sender] >= amount, "insufficient allowance");
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        emit Transfer(from, to, amount);
        return true;
    }

    function freezeAccount(address account, bool frozen) external {
        require(msg.sender == owner, "not owner");
        isFrozen[account] = frozen;
        emit AccountFrozen(account, frozen);
    }
}
