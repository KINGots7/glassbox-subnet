// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-fn 0x07ce9de4 disableAntiBot()
// @glassbox-fn 0x0c42f7c4 setExcludedFromProtection(address,bool)
// @glassbox-fn 0x0dcbcf1c isExcludedFromProtection(address)
// @glassbox-fn 0x8187f516 setPair(address)
// @glassbox-fn 0xa8aa1b31 pair()
// @glassbox-fn 0xd8c6404b antiBotEnabled()
// @glassbox-event 0x1d288f7aba265e8b154b112bbb631ceca5df5fe93a750b2fe042fd1cc826647f PairSet(address)
// @glassbox-event 0x444bc695716061e832f4882d957c364efc9d5af1cd4f799fde622cf36f93b5cd AntiBotDisabled()
// @glassbox-event 0x83f2b279b6151af5a15cdbe8471d34fe8b34aed9bd9514ffeadb57c9ea366e61 ProtectionExclusionSet(address,bool)

// Security note: despite the "AntiBot" wording, the original bytecode lets a non-excluded
// holder send to the pair ONLY in the same block in which they last received from the pair.
// This is honeypot behaviour and is reproduced here for analysis. Do not deploy it for real users.
contract Token {
    mapping(address => uint256) private _balances;                  // slot 0
    mapping(address => mapping(address => uint256)) private _allowances; // slot 1
    uint256 private _totalSupply;                                   // slot 2
    string private _name;                                           // slot 3
    string private _symbol;                                         // slot 4
    address private _owner;                                         // slot 5
    address public pair;                                            // slot 6
    bool public antiBotEnabled = true;                              // slot 6, offset 20
    mapping(address => uint256) private _lastBuyBlock;              // slot 7
    mapping(address => bool) public isExcludedFromProtection;       // slot 8

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event PairSet(address indexed account);
    event AntiBotDisabled();
    event ProtectionExclusionSet(address indexed account, bool excluded);

    error ERC20InsufficientBalance(address sender, uint256 balance, uint256 needed);
    error ERC20InvalidSender(address sender);
    error ERC20InvalidReceiver(address receiver);
    error ERC20InsufficientAllowance(address spender, uint256 allowance, uint256 needed);
    error ERC20InvalidApprover(address approver);
    error ERC20InvalidSpender(address spender);
    error OwnableUnauthorizedAccount(address account);
    error OwnableInvalidOwner(address owner);

    constructor() {
        _name = "cola";
        _symbol = "COLA";
        _transferOwnership(msg.sender);
        _mint(msg.sender, 1_000_000 * 10 ** decimals());
        isExcludedFromProtection[msg.sender] = true;
    }

    modifier onlyOwner() {
        if (owner() != msg.sender) revert OwnableUnauthorizedAccount(msg.sender);
        _;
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

    function allowance(address holder, address spender) public view returns (uint256) {
        return _allowances[holder][spender];
    }

    function owner() public view returns (address) {
        return _owner;
    }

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

    function renounceOwnership() public onlyOwner {
        _transferOwnership(address(0));
    }

    function transferOwnership(address newOwner) public onlyOwner {
        if (newOwner == address(0)) revert OwnableInvalidOwner(address(0));
        _transferOwnership(newOwner);
    }

    function setPair(address account) external onlyOwner {
        pair = account;
        emit PairSet(account);
    }

    function disableAntiBot() external onlyOwner {
        antiBotEnabled = false;
        emit AntiBotDisabled();
    }

    function setExcludedFromProtection(address account, bool excluded) external onlyOwner {
        isExcludedFromProtection[account] = excluded;
        emit ProtectionExclusionSet(account, excluded);
    }

    function _transferOwnership(address newOwner) private {
        address oldOwner = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(oldOwner, newOwner);
    }

    function _mint(address account, uint256 value) private {
        if (account == address(0)) revert ERC20InvalidReceiver(address(0));
        _update(address(0), account, value);
    }

    function _transfer(address from, address to, uint256 value) private {
        if (from == address(0)) revert ERC20InvalidSender(address(0));
        if (to == address(0)) revert ERC20InvalidReceiver(address(0));
        _update(from, to, value);
    }

    function _approve(address holder, address spender, uint256 value, bool emitEvent) private {
        if (holder == address(0)) revert ERC20InvalidApprover(address(0));
        if (spender == address(0)) revert ERC20InvalidSpender(address(0));
        _allowances[holder][spender] = value;
        if (emitEvent) emit Approval(holder, spender, value);
    }

    function _spendAllowance(address holder, address spender, uint256 value) private {
        uint256 current = allowance(holder, spender);
        if (current != type(uint256).max) {
            if (current < value) revert ERC20InsufficientAllowance(spender, current, value);
            unchecked {
                _approve(holder, spender, current - value, false);
            }
        }
    }

    function _update(address from, address to, uint256 value) private {
        if (
            antiBotEnabled && pair != address(0) && !isExcludedFromProtection[from]
                && !isExcludedFromProtection[to]
        ) {
            if (from == pair) {
                _lastBuyBlock[to] = block.number;
            }
            if (to == pair) {
                require(block.number == _lastBuyBlock[from], "AntiBot: transfer cooldown");
            }
        }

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
}
