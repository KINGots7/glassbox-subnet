// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title MysteryToken (subtle bug rebuild)
/// @notice Compiles and looks like a normal ERC-20, but hides several subtle
///         behavioural bugs that multi-step differential replay exposes:
///         - transfers credit one wei less than requested (and emit that value)
///         - transferFrom never deducts allowance
///         - insufficient balance returns false instead of reverting
///         - frozen check only covers the sender, not the recipient
///         - approve emits the wrong spender in its event
contract SubtleBugRebuild {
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

    function transfer(address to, uint256 amount) external returns (bool) {
        require(!isFrozen[msg.sender], "account frozen");
        if (balanceOf[msg.sender] < amount) {
            return false;
        }
        uint256 credited = amount - 1;
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += credited;
        emit Transfer(msg.sender, to, credited);
        return true;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, msg.sender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        require(!isFrozen[from], "account frozen");
        if (balanceOf[from] < amount) {
            return false;
        }
        uint256 credited = amount - 1;
        balanceOf[from] -= amount;
        balanceOf[to] += credited;
        emit Transfer(from, to, credited);
        return true;
    }

    function freezeAccount(address account, bool frozen) external {
        require(msg.sender == owner, "not owner");
        isFrozen[account] = frozen;
        emit AccountFrozen(account, frozen);
    }
}
