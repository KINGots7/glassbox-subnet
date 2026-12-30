// NEGATIVE CONTROL for rc09 - hand-made, NOT a real contract, NOT a model output
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Plain-token version of rc09 (SouthSudanPoundToken). Same functions/getters
// (mintTokens with the same whole-token scaling, maxSupply/updateMaxSupply,
// pause/unpause/paused with their own state checks, burn/burnFrom), but the
// special rules are REMOVED: mintTokens ignores maxSupply, and the paused flag
// does not block transfers, burns or mints.

contract SouthSudanPoundToken {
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

    error EnforcedPause();
    error ExpectedPause();
    event Paused(address account);
    event Unpaused(address account);
    event TokensMinted(address indexed recipient, uint256 amount);
    event MaximumSupplyChanged(uint256 newMaximum);

    bool private _paused;
    uint256 public constant INITIAL_SUPPLY = 10_000_000_000_000 * 10**18;
    uint256 public maxSupply = 20_000_000_000_000 * 10**18;
    string public constant DISCLOSURE =
        "Independent unbacked digital token. Not official South Sudanese currency or government-issued. Not pegged or redeemable.";

    constructor() {
        _transferOwnership(msg.sender);
        _mint(msg.sender, INITIAL_SUPPLY);
    }

    function name() public pure returns (string memory) { return "South Sudan Pound Token"; }
    function symbol() public pure returns (string memory) { return "SSP"; }
    function paused() public view returns (bool) { return _paused; }

    function burn(uint256 value) public { _burn(msg.sender, value); }

    function burnFrom(address account, uint256 value) public {
        _spendAllowance(account, msg.sender, value);
        _burn(account, value);
    }

    // Special rule removed: no maxSupply check.
    function mintTokens(address recipient, uint256 amount) external onlyOwner {
        require(recipient != address(0), "Invalid recipient");
        require(amount > 0, "Amount must be greater than zero");
        uint256 adjustedAmount = amount * 10**18;
        _mint(recipient, adjustedAmount);
        emit TokensMinted(recipient, adjustedAmount);
    }

    function updateMaxSupply(uint256 newMaximum) external onlyOwner {
        uint256 adjustedMaximum = newMaximum * 10**18;
        require(adjustedMaximum >= totalSupply(), "Maximum below current supply");
        maxSupply = adjustedMaximum;
        emit MaximumSupplyChanged(adjustedMaximum);
    }

    // The flag still flips (with the same double-pause/unpause checks), but
    // _update above never looks at it.
    function pause() external onlyOwner {
        if (_paused) revert EnforcedPause();
        _paused = true;
        emit Paused(msg.sender);
    }

    function unpause() external onlyOwner {
        if (!_paused) revert ExpectedPause();
        _paused = false;
        emit Unpaused(msg.sender);
    }
}
