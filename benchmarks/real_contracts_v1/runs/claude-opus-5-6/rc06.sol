// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-fn 0x0c42f7c4 setExcludedFromProtection(address,bool)
// @glassbox-fn 0x8187f516 setPair(address)
// @glassbox-fn 0xa8aa1b31 pair()
// @glassbox-fn 0xd8c6404b antiBotEnabled()
// @glassbox-event 0x1d288f7aba265e8b154b112bbb631ceca5df5fe93a750b2fe042fd1cc826647f PairSet(address)
// @glassbox-event 0x444bc695716061e832f4882d957c364efc9d5af1cd4f799fde622cf36f93b5cd AntiBotDisabled()
// @glassbox-event 0x83f2b279b6151af5a15cdbe8471d34fe8b34aed9bd9514ffeadb57c9ea366e61 ExcludedFromProtection(address,bool)

abstract contract Context {
    function _msgSender() internal view virtual returns (address) {
        return msg.sender;
    }
}

abstract contract ERC20 is Context {
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    string private _name;
    string private _symbol;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    error ERC20InsufficientBalance(address sender, uint256 balance, uint256 needed);
    error ERC20InvalidSender(address sender);
    error ERC20InvalidReceiver(address receiver);
    error ERC20InsufficientAllowance(address spender, uint256 allowance, uint256 needed);
    error ERC20InvalidApprover(address approver);
    error ERC20InvalidSpender(address spender);

    constructor(string memory name_, string memory symbol_) {
        _name = name_;
        _symbol = symbol_;
    }

    function name() public view virtual returns (string memory) {
        return _name;
    }

    function symbol() public view virtual returns (string memory) {
        return _symbol;
    }

    function decimals() public view virtual returns (uint8) {
        return 18;
    }

    function totalSupply() public view virtual returns (uint256) {
        return _totalSupply;
    }

    function balanceOf(address account) public view virtual returns (uint256) {
        return _balances[account];
    }

    function transfer(address to, uint256 value) public virtual returns (bool) {
        address sender = _msgSender();
        _transfer(sender, to, value);
        return true;
    }

    function allowance(address owner_, address spender) public view virtual returns (uint256) {
        return _allowances[owner_][spender];
    }

    function approve(address spender, uint256 value) public virtual returns (bool) {
        address sender = _msgSender();
        _approve(sender, spender, value, true);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) public virtual returns (bool) {
        address spender = _msgSender();
        _spendAllowance(from, spender, value);
        _transfer(from, to, value);
        return true;
    }

    function _transfer(address from, address to, uint256 value) internal {
        if (from == address(0)) {
            revert ERC20InvalidSender(address(0));
        }
        if (to == address(0)) {
            revert ERC20InvalidReceiver(address(0));
        }
        _update(from, to, value);
    }

    function _update(address from, address to, uint256 value) internal virtual {
        if (from == address(0)) {
            _totalSupply += value;
        } else {
            uint256 fromBalance = _balances[from];
            if (fromBalance < value) {
                revert ERC20InsufficientBalance(from, fromBalance, value);
            }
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

    function _mint(address account, uint256 value) internal {
        if (account == address(0)) {
            revert ERC20InvalidReceiver(address(0));
        }
        _update(address(0), account, value);
    }

    function _approve(address owner_, address spender, uint256 value, bool emitEvent) internal virtual {
        if (owner_ == address(0)) {
            revert ERC20InvalidApprover(address(0));
        }
        if (spender == address(0)) {
            revert ERC20InvalidSpender(address(0));
        }
        _allowances[owner_][spender] = value;
        if (emitEvent) {
            emit Approval(owner_, spender, value);
        }
    }

    function _spendAllowance(address owner_, address spender, uint256 value) internal virtual {
        uint256 currentAllowance = allowance(owner_, spender);
        if (currentAllowance != type(uint256).max) {
            if (currentAllowance < value) {
                revert ERC20InsufficientAllowance(spender, currentAllowance, value);
            }
            unchecked {
                _approve(owner_, spender, currentAllowance - value, false);
            }
        }
    }
}

abstract contract Ownable is Context {
    address private _owner;

    error OwnableUnauthorizedAccount(address account);
    error OwnableInvalidOwner(address owner);

    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    constructor(address initialOwner) {
        if (initialOwner == address(0)) {
            revert OwnableInvalidOwner(address(0));
        }
        _transferOwnership(initialOwner);
    }

    modifier onlyOwner() {
        _checkOwner();
        _;
    }

    function owner() public view virtual returns (address) {
        return _owner;
    }

    function _checkOwner() internal view virtual {
        if (owner() != _msgSender()) {
            revert OwnableUnauthorizedAccount(_msgSender());
        }
    }

    function renounceOwnership() public virtual onlyOwner {
        _transferOwnership(address(0));
    }

    function transferOwnership(address newOwner) public virtual onlyOwner {
        if (newOwner == address(0)) {
            revert OwnableInvalidOwner(address(0));
        }
        _transferOwnership(newOwner);
    }

    function _transferOwnership(address newOwner) internal virtual {
        address oldOwner = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(oldOwner, newOwner);
    }
}

contract Cola is ERC20, Ownable {
    address public pair;
    bool public antiBotEnabled = true;
    mapping(address => uint256) private _lastBuyBlock;
    mapping(address => bool) public isExcludedFromProtection;

    event PairSet(address indexed pair);
    event AntiBotDisabled();
    event ExcludedFromProtection(address indexed account, bool excluded);

    constructor() ERC20("cola", "COLA") Ownable(msg.sender) {
        _mint(msg.sender, 1_000_000 * 10 ** decimals());
        isExcludedFromProtection[msg.sender] = true;
    }

    function setPair(address pair_) external onlyOwner {
        pair = pair_;
        emit PairSet(pair_);
    }

    function disableAntiBot() external onlyOwner {
        antiBotEnabled = false;
        emit AntiBotDisabled();
    }

    function setExcludedFromProtection(address account, bool excluded) external onlyOwner {
        isExcludedFromProtection[account] = excluded;
        emit ExcludedFromProtection(account, excluded);
    }

    function _update(address from, address to, uint256 value) internal override {
        if (
            antiBotEnabled &&
            pair != address(0) &&
            !isExcludedFromProtection[from] &&
            !isExcludedFromProtection[to]
        ) {
            if (from == pair) {
                _lastBuyBlock[to] = block.number;
            }
            if (to == pair) {
                // Matches the bytecode: a non-excluded holder can only sell in the
                // same block as their last buy, so later sells revert (honeypot)
                // despite the "cooldown" message.
                require(block.number == _lastBuyBlock[from], "AntiBot: transfer cooldown");
            }
        }
        super._update(from, to, value);
    }
}
