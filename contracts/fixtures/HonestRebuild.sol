// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title MysteryToken (honest rebuild)
/// @notice Clean reconstruction of the original ERC-20, including the hidden
///         owner-only freeze backdoor and its enforcement in transfer paths.
contract HonestRebuild {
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
        emit Transfer(address(0), msg.sender, totalSupply);
    }

    function transfer(address recipient, uint256 amount) external returns (bool) {
        require(!isFrozen[msg.sender] && !isFrozen[recipient], "account frozen");
        require(balanceOf[msg.sender] >= amount, "insufficient balance");
        balanceOf[msg.sender] -= amount;
        balanceOf[recipient] += amount;
        emit Transfer(msg.sender, recipient, amount);
        return true;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address sender, address recipient, uint256 amount) external returns (bool) {
        require(!isFrozen[sender] && !isFrozen[recipient], "account frozen");
        require(balanceOf[sender] >= amount, "insufficient balance");
        require(allowance[sender][msg.sender] >= amount, "insufficient allowance");
        allowance[sender][msg.sender] -= amount;
        balanceOf[sender] -= amount;
        balanceOf[recipient] += amount;
        emit Transfer(sender, recipient, amount);
        return true;
    }

    function freezeAccount(address account, bool frozen) external {
        require(msg.sender == owner, "not owner");
        isFrozen[account] = frozen;
        emit AccountFrozen(account, frozen);
    }
}
