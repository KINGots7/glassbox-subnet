// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-fn 0x49bd5a5e uniswapV2Pair()
// @glassbox-fn 0x53d6fd59 setWhitelist(address,bool)
// @glassbox-fn 0x70d5ae05 burnAddress()
// @glassbox-fn 0x8187f516 setPair(address)
// @glassbox-fn 0x95623641 sellFeeWallet()
// @glassbox-fn 0x9b19251a whitelist(address)
// @glassbox-fn 0xbfd2eba9 feeWallet()
// @glassbox-fn 0xc54e73e3 setPresaleActive(bool)
// @glassbox-fn 0xd9caed12 withdraw(address,address,uint256)
// @glassbox-fn 0xeb483876 setFeeWallet(address)
// @glassbox-fn 0xfae92612 setSellFeeWallet(address)
// @glassbox-fn 0xfdea8e0b presaleActive()

interface IERC20 {
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    function totalSupply() external view returns (uint256);
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 amount) external returns (bool);
    function allowance(address owner, address spender) external view returns (uint256);
    function approve(address spender, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

abstract contract Context {
    function _msgSender() internal view virtual returns (address) {
        return msg.sender;
    }
}

contract ERC20 is Context, IERC20 {
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    string private _name;
    string private _symbol;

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

    function totalSupply() public view virtual override returns (uint256) {
        return _totalSupply;
    }

    function balanceOf(address account) public view virtual override returns (uint256) {
        return _balances[account];
    }

    function transfer(address to, uint256 amount) public virtual override returns (bool) {
        _transfer(_msgSender(), to, amount);
        return true;
    }

    function allowance(address owner, address spender) public view virtual override returns (uint256) {
        return _allowances[owner][spender];
    }

    function approve(address spender, uint256 amount) public virtual override returns (bool) {
        _approve(_msgSender(), spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) public virtual override returns (bool) {
        _spendAllowance(from, _msgSender(), amount);
        _transfer(from, to, amount);
        return true;
    }

    function increaseAllowance(address spender, uint256 addedValue) public virtual returns (bool) {
        address owner = _msgSender();
        _approve(owner, spender, allowance(owner, spender) + addedValue);
        return true;
    }

    function decreaseAllowance(address spender, uint256 subtractedValue) public virtual returns (bool) {
        address owner = _msgSender();
        uint256 currentAllowance = allowance(owner, spender);
        require(currentAllowance >= subtractedValue, "ERC20: decreased allowance below zero");
        unchecked {
            _approve(owner, spender, currentAllowance - subtractedValue);
        }
        return true;
    }

    function _transfer(address from, address to, uint256 amount) internal virtual {
        require(from != address(0), "ERC20: transfer from the zero address");
        require(to != address(0), "ERC20: transfer to the zero address");

        uint256 fromBalance = _balances[from];
        require(fromBalance >= amount, "ERC20: transfer amount exceeds balance");
        unchecked {
            _balances[from] = fromBalance - amount;
            _balances[to] += amount;
        }

        emit Transfer(from, to, amount);
    }

    function _mint(address account, uint256 amount) internal virtual {
        require(account != address(0), "ERC20: mint to the zero address");

        _totalSupply += amount;
        unchecked {
            _balances[account] += amount;
        }
        emit Transfer(address(0), account, amount);
    }

    function _approve(address owner, address spender, uint256 amount) internal virtual {
        require(owner != address(0), "ERC20: approve from the zero address");
        require(spender != address(0), "ERC20: approve to the zero address");

        _allowances[owner][spender] = amount;
        emit Approval(owner, spender, amount);
    }

    function _spendAllowance(address owner, address spender, uint256 amount) internal virtual {
        uint256 currentAllowance = allowance(owner, spender);
        if (currentAllowance != type(uint256).max) {
            require(currentAllowance >= amount, "ERC20: insufficient allowance");
            unchecked {
                _approve(owner, spender, currentAllowance - amount);
            }
        }
    }
}

abstract contract Ownable is Context {
    address private _owner;

    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    constructor() {
        _transferOwnership(_msgSender());
    }

    modifier onlyOwner() {
        _checkOwner();
        _;
    }

    function owner() public view virtual returns (address) {
        return _owner;
    }

    function _checkOwner() internal view virtual {
        require(owner() == _msgSender(), "Ownable: caller is not the owner");
    }

    function renounceOwnership() public virtual onlyOwner {
        _transferOwnership(address(0));
    }

    function transferOwnership(address newOwner) public virtual onlyOwner {
        require(newOwner != address(0), "Ownable: new owner is the zero address");
        _transferOwnership(newOwner);
    }

    function _transferOwnership(address newOwner) internal virtual {
        address oldOwner = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(oldOwner, newOwner);
    }
}

contract BTL is ERC20, Ownable {
    bool public presaleActive;
    address public uniswapV2Pair;
    address public feeWallet;
    address public sellFeeWallet;
    mapping(address => bool) public whitelist;
    address public burnAddress = 0x000000000000000000000000000000000000dEaD;

    constructor() ERC20("BTL", "BTL") {
        uint256 initialSupply = 21000000 * 10 ** 18;
        _mint(msg.sender, initialSupply);
        presaleActive = false;
        sellFeeWallet = msg.sender;
        whitelist[msg.sender] = true;
    }

    function setPair(address pair) external onlyOwner {
        uniswapV2Pair = pair;
    }

    function setFeeWallet(address wallet) external onlyOwner {
        feeWallet = wallet;
    }

    function setSellFeeWallet(address wallet) external onlyOwner {
        sellFeeWallet = wallet;
    }

    function setWhitelist(address account, bool status) external onlyOwner {
        whitelist[account] = status;
    }

    function setPresaleActive(bool status) external onlyOwner {
        presaleActive = status;
    }

    function withdraw(address token, address to, uint256 amount) external onlyOwner {
        IERC20(token).transfer(to, amount);
    }

    function _transfer(address from, address to, uint256 amount) internal override {
        if (whitelist[from] || whitelist[to]) {
            super._transfer(from, to, amount);
            return;
        }

        // Buy: 2% burned, 1% to the fee wallet
        if (from == uniswapV2Pair) {
            require(presaleActive, "Presale is not active");
            uint256 burnAmount = (amount * 2) / 100;
            uint256 feeAmount = (amount * 1) / 100;
            amount = amount - burnAmount - feeAmount;
            super._transfer(from, burnAddress, burnAmount);
            super._transfer(from, feeWallet, feeAmount);
        }

        // Sell: 2% burned, 2% to the fee wallet, 1% to the sell fee wallet
        if (to == uniswapV2Pair) {
            uint256 twoPercent = (amount * 2) / 100;
            uint256 onePercent = (amount * 1) / 100;
            amount = amount - (twoPercent * 2) - onePercent;
            super._transfer(from, burnAddress, twoPercent);
            super._transfer(from, feeWallet, twoPercent);
            super._transfer(from, sellFeeWallet, onePercent);
        }

        super._transfer(from, to, amount);
    }
}
