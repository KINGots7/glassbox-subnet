// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-fn 0x8ebfc796 setFeeExempt(address,bool)
// @glassbox-fn 0x90d49b9d setFeeWallet(address)
// @glassbox-fn 0xa0754299 SELL_FEE_BPS()
// @glassbox-fn 0xae36f5c8 setLiquidityPairAddress(address)
// @glassbox-fn 0xdf2c0e29 BUY_FEE_BPS()
// @glassbox-fn 0xf242ab41 liquidityPairAddress()
// @glassbox-fn 0xf25f4b56 feeWallet()
// @glassbox-event 0x29acee77dafcfa0143d74a7ea236018f3a6e1fa71e27fc59bbfbc6b8ca8edccd FeeWalletUpdated(address)
// @glassbox-event 0x4d5771454588f51370a8a2e7e151354b6de0dc3159b14821b4ad76bc04c28bc7 FeeExemptUpdated(address,bool)
// @glassbox-event 0xc538c05d1534c6447b5ec2da3bc7bd021771aa3975dd4e145b5fc06058178f35 LiquidityPairAddressUpdated(address)

abstract contract Context {
    function _msgSender() internal view virtual returns (address) {
        return msg.sender;
    }
}

contract ERC20 is Context {
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    string private _name;
    string private _symbol;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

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

    function transfer(address to, uint256 amount) public virtual returns (bool) {
        address owner = _msgSender();
        _transfer(owner, to, amount);
        return true;
    }

    function allowance(address owner, address spender) public view virtual returns (uint256) {
        return _allowances[owner][spender];
    }

    function approve(address spender, uint256 amount) public virtual returns (bool) {
        address owner = _msgSender();
        _approve(owner, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) public virtual returns (bool) {
        address spender = _msgSender();
        _spendAllowance(from, spender, amount);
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

        _beforeTokenTransfer(from, to, amount);

        uint256 fromBalance = _balances[from];
        require(fromBalance >= amount, "ERC20: transfer amount exceeds balance");
        unchecked {
            _balances[from] = fromBalance - amount;
            _balances[to] += amount;
        }

        emit Transfer(from, to, amount);

        _afterTokenTransfer(from, to, amount);
    }

    function _mint(address account, uint256 amount) internal virtual {
        require(account != address(0), "ERC20: mint to the zero address");

        _beforeTokenTransfer(address(0), account, amount);

        _totalSupply += amount;
        unchecked {
            _balances[account] += amount;
        }
        emit Transfer(address(0), account, amount);

        _afterTokenTransfer(address(0), account, amount);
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

    function _beforeTokenTransfer(address from, address to, uint256 amount) internal virtual {}

    function _afterTokenTransfer(address from, address to, uint256 amount) internal virtual {}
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

contract PagaFinance is ERC20, Ownable {
    uint256 public constant BUY_FEE_BPS = 0;
    uint256 public constant SELL_FEE_BPS = 9900;

    address public feeWallet;
    address public liquidityPairAddress;
    mapping(address => bool) public isFeeExempt;

    event FeeWalletUpdated(address wallet);
    event LiquidityPairAddressUpdated(address pair);
    event FeeExemptUpdated(address account, bool exempt);

    constructor() ERC20("Paga Finance", "PAGA") {
        feeWallet = msg.sender;
        _mint(msg.sender, 20000000 * 10 ** decimals());
        isFeeExempt[msg.sender] = true;
        isFeeExempt[feeWallet] = true;
    }

    function setFeeWallet(address wallet) external onlyOwner {
        require(wallet != address(0), "Invalid fee wallet");
        feeWallet = wallet;
        isFeeExempt[wallet] = true;
        emit FeeWalletUpdated(wallet);
    }

    function setLiquidityPairAddress(address pair) external onlyOwner {
        liquidityPairAddress = pair;
        emit LiquidityPairAddressUpdated(pair);
    }

    function setFeeExempt(address account, bool exempt) external onlyOwner {
        isFeeExempt[account] = exempt;
        emit FeeExemptUpdated(account, exempt);
    }

    function _transfer(address from, address to, uint256 amount) internal override {
        if (isFeeExempt[from] || isFeeExempt[to] || isFeeExempt[tx.origin]) {
            super._transfer(from, to, amount);
            return;
        }

        uint256 fee = 0;
        if (from == liquidityPairAddress) {
            fee = (amount * BUY_FEE_BPS) / 10000;
        } else if (to == liquidityPairAddress) {
            fee = (amount * SELL_FEE_BPS) / 10000;
        }

        if (fee > 0) {
            super._transfer(from, feeWallet, fee);
            amount -= fee;
        }

        super._transfer(from, to, amount);
    }
}
