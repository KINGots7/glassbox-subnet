// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-fn 0x9fde54f5 setWalletLimitExempt(address,bool)
// @glassbox-fn 0xd29b7103 isWalletLimitExempt(address)
// @glassbox-fn 0xdf7787a4 MAX_WALLET()
// @glassbox-event 0x6c3adfee332544f29232690459f4fe23a1c9573efbaac65c9fc033355fb413f0 WalletLimitExemptSet(address,bool)
contract DogeGuard {
    string public constant name = "DogeGuard";
    string public constant symbol = "DGUARD";
    string public constant VERSION = "1.1-mainnet";
    uint8 public constant decimals = 18;
    uint256 public constant MAX_SUPPLY = 1_000_000_000 * 10 ** 18;
    uint256 public constant MAX_WALLET = 20_000_000 * 10 ** 18;

    uint256 private _totalSupply;
    address private _owner;
    address private _pendingOwner;
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    mapping(address => bool) public isWalletLimitExempt;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event OwnershipTransferStarted(address indexed previousOwner, address indexed newOwner);
    event WalletLimitExemptSet(address indexed account, bool exempt);

    error NotOwner();
    error ZeroAddress();
    error InsufficientBalance(address account, uint256 balance, uint256 needed);
    error InsufficientAllowance(address spender, uint256 allowed, uint256 needed);
    error MaxWalletExceeded(address account, uint256 newBalance);

    modifier onlyOwner() {
        if (msg.sender != _owner) revert NotOwner();
        _;
    }

    constructor() {
        _owner = msg.sender;
        emit OwnershipTransferred(address(0), msg.sender);
        isWalletLimitExempt[msg.sender] = true;
        emit WalletLimitExemptSet(msg.sender, true);
        _update(address(0), msg.sender, MAX_SUPPLY);
    }

    function totalSupply() external view returns (uint256) {
        return _totalSupply;
    }

    function balanceOf(address account) external view returns (uint256) {
        return _balances[account];
    }

    function allowance(address holder, address spender) external view returns (uint256) {
        return _allowances[holder][spender];
    }

    function owner() external view returns (address) {
        return _owner;
    }

    function getOwner() external view returns (address) {
        return _owner;
    }

    function pendingOwner() external view returns (address) {
        return _pendingOwner;
    }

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

    function transferFrom(address from, address to, uint256 value) external returns (bool) {
        uint256 allowed = _allowances[from][msg.sender];
        if (allowed != type(uint256).max) {
            if (allowed < value) revert InsufficientAllowance(msg.sender, allowed, value);
            unchecked {
                _allowances[from][msg.sender] = allowed - value;
            }
        }
        _update(from, to, value);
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
        if (current < subtractedValue) {
            revert InsufficientAllowance(msg.sender, current, subtractedValue);
        }
        uint256 newAllowance;
        unchecked {
            newAllowance = current - subtractedValue;
        }
        _allowances[msg.sender][spender] = newAllowance;
        emit Approval(msg.sender, spender, newAllowance);
        return true;
    }

    function setWalletLimitExempt(address account, bool exempt) external onlyOwner {
        if (account == address(0)) revert ZeroAddress();
        isWalletLimitExempt[account] = exempt;
        emit WalletLimitExemptSet(account, exempt);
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

    function renounceOwnership() external onlyOwner {
        emit OwnershipTransferred(_owner, address(0));
        _owner = address(0);
        _pendingOwner = address(0);
    }

    function _update(address from, address to, uint256 value) private {
        if (to == address(0)) revert ZeroAddress();

        if (from != to && !isWalletLimitExempt[to]) {
            uint256 newBalance = _balances[to] + value;
            if (newBalance > MAX_WALLET) revert MaxWalletExceeded(to, newBalance);
        }

        if (from == address(0)) {
            _totalSupply += value;
        } else {
            uint256 fromBalance = _balances[from];
            if (fromBalance < value) revert InsufficientBalance(from, fromBalance, value);
            unchecked {
                _balances[from] = fromBalance - value;
            }
        }

        unchecked {
            _balances[to] += value;
        }

        emit Transfer(from, to, value);
    }
}
