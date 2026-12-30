// NEGATIVE CONTROL for rc07 - hand-made, NOT a real contract, NOT a model output
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Plain-token version of rc07 (RIFT). Same functions/getters
// (registerExchangeTarget with its checks, poolAccess/setPoolAccess), but the
// special rule is REMOVED: setPoolAccess(false) does NOT block sells.

contract RIFT {
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    error ERC20InsufficientBalance(address sender, uint256 balance, uint256 needed);
    error ERC20InvalidSender(address sender);
    error ERC20InvalidReceiver(address receiver);
    error ERC20InsufficientAllowance(address spender, uint256 allowance, uint256 needed);
    error ERC20InvalidApprover(address approver);
    error ERC20InvalidSpender(address spender);
    error OwnableUnauthorizedAccount(address account);
    error OwnableInvalidOwner(address owner);

    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    address private _owner;

    modifier onlyOwner() {
        if (msg.sender != _owner) revert OwnableUnauthorizedAccount(msg.sender);
        _;
    }

    function decimals() public pure returns (uint8) { return 18; }
    function totalSupply() public view returns (uint256) { return _totalSupply; }
    function balanceOf(address account) public view returns (uint256) { return _balances[account]; }
    function owner() public view returns (address) { return _owner; }
    function allowance(address holder, address spender) public view returns (uint256) { return _allowances[holder][spender]; }

    function transfer(address to, uint256 value) public returns (bool) {
        _transfer(msg.sender, to, value);
        return true;
    }

    function approve(address spender, uint256 value) public returns (bool) {
        _approve(msg.sender, spender, value, true);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) public returns (bool) {
        _spendAllowance(from, msg.sender, value);
        _transfer(from, to, value);
        return true;
    }

    function renounceOwnership() public onlyOwner { _transferOwnership(address(0)); }

    function transferOwnership(address newOwner) public onlyOwner {
        if (newOwner == address(0)) revert OwnableInvalidOwner(address(0));
        _transferOwnership(newOwner);
    }

    function _transferOwnership(address newOwner) internal {
        address oldOwner = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(oldOwner, newOwner);
    }

    function _transfer(address from, address to, uint256 value) internal {
        if (from == address(0)) revert ERC20InvalidSender(address(0));
        if (to == address(0)) revert ERC20InvalidReceiver(address(0));
        _update(from, to, value);
    }

    // Plain balance update (no special rule).
    function _update(address from, address to, uint256 value) internal {
        if (from == address(0)) {
            _totalSupply += value;
        } else {
            uint256 fromBalance = _balances[from];
            if (fromBalance < value) revert ERC20InsufficientBalance(from, fromBalance, value);
            unchecked { _balances[from] = fromBalance - value; }
        }
        if (to == address(0)) {
            unchecked { _totalSupply -= value; }
        } else {
            unchecked { _balances[to] += value; }
        }
        emit Transfer(from, to, value);
    }

    function _mint(address account, uint256 value) internal {
        if (account == address(0)) revert ERC20InvalidReceiver(address(0));
        _update(address(0), account, value);
    }

    function _burn(address account, uint256 value) internal {
        if (account == address(0)) revert ERC20InvalidSender(address(0));
        _update(account, address(0), value);
    }

    function _approve(address holder, address spender, uint256 value, bool emitEvent) internal {
        if (holder == address(0)) revert ERC20InvalidApprover(address(0));
        if (spender == address(0)) revert ERC20InvalidSpender(address(0));
        _allowances[holder][spender] = value;
        if (emitEvent) emit Approval(holder, spender, value);
    }

    function _spendAllowance(address holder, address spender, uint256 value) internal {
        uint256 current = allowance(holder, spender);
        if (current != type(uint256).max) {
            if (current < value) revert ERC20InsufficientAllowance(spender, current, value);
            unchecked { _approve(holder, spender, current - value, false); }
        }
    }

    address public exchangeTarget;
    bool public poolAccess = true;

    constructor() {
        _transferOwnership(msg.sender);
        _mint(msg.sender, 21_000_000 * 10 ** 18);
    }

    function name() public pure returns (string memory) { return "RIFT"; }
    function symbol() public pure returns (string memory) { return "RIFT"; }

    function registerExchangeTarget(address pair) external onlyOwner {
        require(pair != address(0), "Invalid pair address");
        require(exchangeTarget == address(0), "Pair already registered");
        exchangeTarget = pair;
    }

    function setPoolAccess(bool status) external onlyOwner {
        poolAccess = status;
    }
}
