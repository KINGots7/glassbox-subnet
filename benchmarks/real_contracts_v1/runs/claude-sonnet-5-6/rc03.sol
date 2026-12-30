// SPDX-License-Identifier: MIT
// Reconstructed from the creation bytecode. Not compiled or tested: no solc was available.
pragma solidity 0.8.20;

// @glassbox-fn 0x70d5ae05 burnAddress()
// @glassbox-fn 0xbfd2eba9 marketingWallet()
// @glassbox-fn 0x95623641 liquidityWallet()
// @glassbox-fn 0xfdea8e0b presaleActive()
// @glassbox-fn 0x9b19251a whitelist(address)
// @glassbox-fn 0x8187f516 setPair(address)
// @glassbox-fn 0xc54e73e3 setPresaleActive(bool)
// @glassbox-fn 0xeb483876 setMarketingWallet(address)
// @glassbox-fn 0xfae92612 setLiquidityWallet(address)
// @glassbox-fn 0xd9caed12 withdraw(address,address,uint256)

interface IERC20Transfer {
    function transfer(address to, uint256 amount) external returns (bool);
}

contract Token {
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    string private _name;
    string private _symbol;

    address private _owner;
    bool public presaleActive;

    address public uniswapV2Pair;
    address public marketingWallet;
    address public liquidityWallet;
    mapping(address => bool) public whitelist;
    address public burnAddress = address(0xdead);

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    constructor() {
        _name = "BTL";
        _symbol = "BTL";
        _transferOwnership(msg.sender);
        _mint(msg.sender, 21000000 * 10 ** 18);
        presaleActive = false;
        liquidityWallet = msg.sender;
        whitelist[msg.sender] = true;
    }

    modifier onlyOwner() {
        require(owner() == msg.sender, "Ownable: caller is not the owner");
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

    function owner() public view returns (address) {
        return _owner;
    }

    function allowance(address holder, address spender) public view returns (uint256) {
        return _allowances[holder][spender];
    }

    function transfer(address to, uint256 amount) public returns (bool) {
        _transfer(msg.sender, to, amount);
        return true;
    }

    function approve(address spender, uint256 amount) public returns (bool) {
        _approve(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) public returns (bool) {
        _spendAllowance(from, msg.sender, amount);
        _transfer(from, to, amount);
        return true;
    }

    function increaseAllowance(address spender, uint256 addedValue) public returns (bool) {
        address holder = msg.sender;
        _approve(holder, spender, allowance(holder, spender) + addedValue);
        return true;
    }

    function decreaseAllowance(address spender, uint256 subtractedValue) public returns (bool) {
        address holder = msg.sender;
        uint256 current = allowance(holder, spender);
        require(current >= subtractedValue, "ERC20: decreased allowance below zero");
        unchecked {
            _approve(holder, spender, current - subtractedValue);
        }
        return true;
    }

    function renounceOwnership() public onlyOwner {
        _transferOwnership(address(0));
    }

    function transferOwnership(address newOwner) public onlyOwner {
        require(newOwner != address(0), "Ownable: new owner is the zero address");
        _transferOwnership(newOwner);
    }

    function setWhitelist(address account, bool status) external onlyOwner {
        whitelist[account] = status;
    }

    function setPair(address pair) external onlyOwner {
        uniswapV2Pair = pair;
    }

    function setPresaleActive(bool active) external onlyOwner {
        presaleActive = active;
    }

    function setMarketingWallet(address wallet) external onlyOwner {
        marketingWallet = wallet;
    }

    function setLiquidityWallet(address wallet) external onlyOwner {
        liquidityWallet = wallet;
    }

    function withdraw(address token, address to, uint256 amount) external onlyOwner {
        IERC20Transfer(token).transfer(to, amount);
    }

    function _transferOwnership(address newOwner) internal {
        address oldOwner = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(oldOwner, newOwner);
    }

    function _mint(address account, uint256 amount) internal {
        require(account != address(0), "ERC20: mint to the zero address");
        _totalSupply += amount;
        unchecked {
            _balances[account] += amount;
        }
        emit Transfer(address(0), account, amount);
    }

    function _approve(address holder, address spender, uint256 amount) internal {
        require(holder != address(0), "ERC20: approve from the zero address");
        require(spender != address(0), "ERC20: approve to the zero address");
        _allowances[holder][spender] = amount;
        emit Approval(holder, spender, amount);
    }

    function _spendAllowance(address holder, address spender, uint256 amount) internal {
        uint256 current = allowance(holder, spender);
        if (current != type(uint256).max) {
            require(current >= amount, "ERC20: insufficient allowance");
            unchecked {
                _approve(holder, spender, current - amount);
            }
        }
    }

    function _transfer(address from, address to, uint256 amount) internal {
        if (whitelist[from] || whitelist[to]) {
            _basicTransfer(from, to, amount);
            return;
        }

        if (from == uniswapV2Pair) {
            require(presaleActive, "Presale is not active");
            uint256 burnFee = amount * 2 / 100;
            uint256 marketingFee = amount * 1 / 100;
            amount = amount - burnFee - marketingFee;
            _basicTransfer(from, burnAddress, burnFee);
            _basicTransfer(from, marketingWallet, marketingFee);
        }

        if (to == uniswapV2Pair) {
            uint256 burnFee = amount * 2 / 100;
            uint256 liquidityFee = amount * 1 / 100;
            amount = amount - burnFee * 2 - liquidityFee;
            _basicTransfer(from, burnAddress, burnFee);
            _basicTransfer(from, marketingWallet, burnFee);
            _basicTransfer(from, liquidityWallet, liquidityFee);
        }

        _basicTransfer(from, to, amount);
    }

    function _basicTransfer(address from, address to, uint256 amount) internal {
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
}
