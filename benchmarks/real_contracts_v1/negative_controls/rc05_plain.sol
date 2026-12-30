// NEGATIVE CONTROL for rc05 - hand-made, NOT a real contract, NOT a model output
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Plain-token version of rc05 (DogeGuard). Same functions/getters (MAX_WALLET
// still reads 20,000,000 tokens, setExempt still stores the flag), but the
// special rule is REMOVED: no max-wallet check on receiving wallets.

contract DogeGuard {
    string public constant name = "DogeGuard";
    string public constant symbol = "DGUARD";
    uint8 public constant decimals = 18;
    uint256 public constant MAX_SUPPLY = 1_000_000_000 * 10 ** 18;
    uint256 public constant MAX_WALLET = 20_000_000 * 10 ** 18;
    string public constant VERSION = "1.1-mainnet";

    uint256 private _totalSupply;
    address private _owner;
    address private _pendingOwner;
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    mapping(address => bool) public isExemptFromMaxWallet;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event ExemptionUpdated(address indexed account, bool exempt);
    event OwnershipTransferStarted(address indexed previousOwner, address indexed newOwner);

    error NotOwner();
    error ZeroAddress();
    error InsufficientBalance(address from, uint256 balance, uint256 needed);
    error InsufficientAllowance(address spender, uint256 allowance, uint256 needed);

    modifier onlyOwner() {
        if (msg.sender != _owner) revert NotOwner();
        _;
    }

    constructor() {
        _owner = msg.sender;
        emit OwnershipTransferred(address(0), msg.sender);
        isExemptFromMaxWallet[msg.sender] = true;
        emit ExemptionUpdated(msg.sender, true);
        _update(address(0), msg.sender, MAX_SUPPLY);
    }

    function owner() external view returns (address) { return _owner; }
    function getOwner() external view returns (address) { return _owner; }
    function pendingOwner() external view returns (address) { return _pendingOwner; }

    function renounceOwnership() external onlyOwner {
        emit OwnershipTransferred(_owner, address(0));
        _owner = address(0);
        _pendingOwner = address(0);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroAddress();
        _pendingOwner = newOwner;
        emit OwnershipTransferStarted(_owner, newOwner);
    }

    function acceptOwnership() external {
        if (msg.sender != _pendingOwner) revert NotOwner();
        emit OwnershipTransferred(_owner, msg.sender);
        _owner = msg.sender;
        _pendingOwner = address(0);
    }

    function setExempt(address account, bool exempt) external onlyOwner {
        if (account == address(0)) revert ZeroAddress();
        isExemptFromMaxWallet[account] = exempt;
        emit ExemptionUpdated(account, exempt);
    }

    function totalSupply() external view returns (uint256) { return _totalSupply; }
    function balanceOf(address account) external view returns (uint256) { return _balances[account]; }
    function allowance(address account, address spender) external view returns (uint256) { return _allowances[account][spender]; }

    function transfer(address to, uint256 value) external returns (bool) {
        _update(msg.sender, to, value);
        return true;
    }

    function approve(address spender, uint256 value) external returns (bool) {
        if (spender == address(0)) revert ZeroAddress();
        _allowances[msg.sender][spender] = value;
        emit Approval(msg.sender, spender, value);
        return true;
    }

    function increaseAllowance(address spender, uint256 addedValue) external returns (bool) {
        if (spender == address(0)) revert ZeroAddress();
        uint256 newAllowance = _allowances[msg.sender][spender] + addedValue;
        _allowances[msg.sender][spender] = newAllowance;
        emit Approval(msg.sender, spender, newAllowance);
        return true;
    }

    function decreaseAllowance(address spender, uint256 subtractedValue) external returns (bool) {
        if (spender == address(0)) revert ZeroAddress();
        uint256 current = _allowances[msg.sender][spender];
        if (current < subtractedValue) revert InsufficientAllowance(msg.sender, current, subtractedValue);
        unchecked {
            _allowances[msg.sender][spender] = current - subtractedValue;
            emit Approval(msg.sender, spender, current - subtractedValue);
        }
        return true;
    }

    function transferFrom(address from, address to, uint256 value) external returns (bool) {
        uint256 allowed = _allowances[from][msg.sender];
        if (allowed != type(uint256).max) {
            if (allowed < value) revert InsufficientAllowance(msg.sender, allowed, value);
            unchecked { _allowances[from][msg.sender] = allowed - value; }
        }
        _update(from, to, value);
        return true;
    }

    // Special rule removed: no MAX_WALLET check.
    function _update(address from, address to, uint256 value) internal {
        if (to == address(0)) revert ZeroAddress();
        if (from == address(0)) {
            _totalSupply += value;
        } else {
            uint256 fromBalance = _balances[from];
            if (fromBalance < value) revert InsufficientBalance(from, fromBalance, value);
            unchecked { _balances[from] = fromBalance - value; }
        }
        unchecked { _balances[to] += value; }
        emit Transfer(from, to, value);
    }
}
