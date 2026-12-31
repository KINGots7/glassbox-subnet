// NEGATIVE CONTROL for rc03 - hand-made, NOT a real contract, NOT a model output
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Plain-token version of rc03 (BTL "Token"). Same functions/getters and owner
// setters, but the special rule is REMOVED: no presale gate on buys from the
// pair and no burn/LP/market fees on buys or sells. Everything is a plain transfer.

interface IERC20Like {
    function transfer(address to, uint256 amount) external returns (bool);
}

contract Token {
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    address private _owner;

    bool public presale;
    address public uniswapV2Pair;
    address public lpFeeAddress;
    address public marketAddress;
    mapping(address => bool) public whitelist;
    address public burnAddress = 0x000000000000000000000000000000000000dEaD;

    modifier onlyOwner() {
        require(_owner == msg.sender, "Ownable: caller is not the owner");
        _;
    }

    constructor() {
        _transferOwnership(msg.sender);
        _mint(msg.sender, 21000000 * (10 ** 18));
        presale = false;
        marketAddress = msg.sender;
        whitelist[msg.sender] = true;
    }

    function name() public pure returns (string memory) { return "BTL"; }
    function symbol() public pure returns (string memory) { return "BTL"; }
    function decimals() public pure returns (uint8) { return 18; }
    function totalSupply() public view returns (uint256) { return _totalSupply; }
    function balanceOf(address account) public view returns (uint256) { return _balances[account]; }
    function owner() public view returns (address) { return _owner; }
    function allowance(address holder, address spender) public view returns (uint256) { return _allowances[holder][spender]; }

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
        _approve(msg.sender, spender, allowance(msg.sender, spender) + addedValue);
        return true;
    }

    function decreaseAllowance(address spender, uint256 subtractedValue) public returns (bool) {
        uint256 current = allowance(msg.sender, spender);
        require(current >= subtractedValue, "ERC20: decreased allowance below zero");
        unchecked { _approve(msg.sender, spender, current - subtractedValue); }
        return true;
    }

    function renounceOwnership() public onlyOwner { _transferOwnership(address(0)); }

    function transferOwnership(address newOwner) public onlyOwner {
        require(newOwner != address(0), "Ownable: new owner is the zero address");
        _transferOwnership(newOwner);
    }

    function setPair(address _pair) external onlyOwner { uniswapV2Pair = _pair; }
    function setPresale(bool _st) external onlyOwner { presale = _st; }
    function setWhitelist(address account, bool _st) external onlyOwner { whitelist[account] = _st; }
    function setLpFeeAddress(address addr) external onlyOwner { lpFeeAddress = addr; }
    function setMarketAddress(address addr) external onlyOwner { marketAddress = addr; }

    function withdraw(address token, address recipient, uint256 amount) public onlyOwner {
        IERC20Like(token).transfer(recipient, amount);
    }

    // Special rule removed: plain transfer only.
    function _transfer(address from, address to, uint256 amount) internal {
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

    function _mint(address account, uint256 amount) internal {
        require(account != address(0), "ERC20: mint to the zero address");
        _totalSupply += amount;
        unchecked { _balances[account] += amount; }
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
            unchecked { _approve(holder, spender, current - amount); }
        }
    }

    function _transferOwnership(address newOwner) internal {
        address oldOwner = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(oldOwner, newOwner);
    }
}
