// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-fn 0xf0dda65c mintTokens(address,uint256)
// @glassbox-fn 0xf103b433 setMaximumSupply(uint256)
// @glassbox-fn 0xf15da599 DISCLAIMER()
// @glassbox-fn 0xd5abeb01 maxSupply()
// @glassbox-event 0x3f2c9d57c068687834f0de942a9babb9e5acab57d516d3480a3c16ee165a4273 TokensMinted(address,uint256)
// @glassbox-event 0xbcc8c56e19f7f43093ce6555a515ef6c34e33b5cc1b59bfaff7102f292de6b62 MaximumSupplyUpdated(uint256)

contract Candidate {
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    string private _name;
    string private _symbol;
    bool private _paused;
    address private _owner;

    uint256 public maxSupply = 20_000_000_000_000 * 10 ** 18;
    uint256 public constant INITIAL_SUPPLY = 10_000_000_000_000 * 10 ** 18;
    string public constant DISCLAIMER =
        "Independent unbacked digital token. Not official South Sudanese currency or government-issued. Not pegged or redeemable.";

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event Paused(address account);
    event Unpaused(address account);
    event TokensMinted(address indexed recipient, uint256 amount);
    event MaximumSupplyUpdated(uint256 newMaximumSupply);

    error OwnableUnauthorizedAccount(address account);
    error OwnableInvalidOwner(address owner);
    error ERC20InsufficientBalance(address sender, uint256 balance, uint256 needed);
    error ERC20InvalidSender(address sender);
    error ERC20InvalidReceiver(address receiver);
    error ERC20InsufficientAllowance(address spender, uint256 allowance, uint256 needed);
    error ERC20InvalidApprover(address approver);
    error ERC20InvalidSpender(address spender);
    error EnforcedPause();
    error ExpectedPause();

    modifier onlyOwner() {
        if (owner() != msg.sender) revert OwnableUnauthorizedAccount(msg.sender);
        _;
    }

    constructor() {
        _name = "South Sudan Pound Token";
        _symbol = "SSP";
        _transferOwnership(msg.sender);
        _mint(msg.sender, INITIAL_SUPPLY);
    }

    function name() public view returns (string memory) {
        return _name;
    }

    function symbol() public view returns (string memory) {
        return _symbol;
    }

    function decimals() public pure returns (uint8) {
        return 18;
    }

    function totalSupply() public view returns (uint256) {
        return _totalSupply;
    }

    function balanceOf(address account) public view returns (uint256) {
        return _balances[account];
    }

    function owner() public view returns (address) {
        return _owner;
    }

    function paused() public view returns (bool) {
        return _paused;
    }

    function allowance(address holder, address spender) public view returns (uint256) {
        return _allowances[holder][spender];
    }

    function approve(address spender, uint256 value) public returns (bool) {
        _approve(msg.sender, spender, value, true);
        return true;
    }

    function transfer(address to, uint256 value) public returns (bool) {
        _transfer(msg.sender, to, value);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) public returns (bool) {
        _spendAllowance(from, msg.sender, value);
        _transfer(from, to, value);
        return true;
    }

    function burn(uint256 value) public {
        _burn(msg.sender, value);
    }

    function burnFrom(address account, uint256 value) public {
        _spendAllowance(account, msg.sender, value);
        _burn(account, value);
    }

    function pause() public onlyOwner {
        if (_paused) revert EnforcedPause();
        _paused = true;
        emit Paused(msg.sender);
    }

    function unpause() public onlyOwner {
        if (!_paused) revert ExpectedPause();
        _paused = false;
        emit Unpaused(msg.sender);
    }

    function mintTokens(address recipient, uint256 amount) public onlyOwner {
        require(recipient != address(0), "Invalid recipient");
        require(amount > 0, "Amount must be greater than zero");
        uint256 value = amount * 10 ** 18;
        require(totalSupply() + value <= maxSupply, "Maximum supply exceeded");
        _mint(recipient, value);
        emit TokensMinted(recipient, value);
    }

    function setMaximumSupply(uint256 amount) public onlyOwner {
        uint256 value = amount * 10 ** 18;
        require(value >= totalSupply(), "Maximum below current supply");
        maxSupply = value;
        emit MaximumSupplyUpdated(value);
    }

    function renounceOwnership() public onlyOwner {
        _transferOwnership(address(0));
    }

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

    function _mint(address account, uint256 value) internal {
        if (account == address(0)) revert ERC20InvalidReceiver(address(0));
        _update(address(0), account, value);
    }

    function _burn(address account, uint256 value) internal {
        if (account == address(0)) revert ERC20InvalidSender(address(0));
        _update(account, address(0), value);
    }

    function _update(address from, address to, uint256 value) internal {
        if (_paused) revert EnforcedPause();
        if (from == address(0)) {
            _totalSupply += value;
        } else {
            uint256 fromBalance = _balances[from];
            if (fromBalance < value) revert ERC20InsufficientBalance(from, fromBalance, value);
            unchecked {
                _balances[from] = fromBalance - value;
            }
        }
        if (to == address(0)) {
            unchecked {
                _totalSupply -= value;
            }
        } else {
            unchecked {
                _balances[to] += value;
            }
        }
        emit Transfer(from, to, value);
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
            unchecked {
                _approve(holder, spender, current - value, false);
            }
        }
    }
}
