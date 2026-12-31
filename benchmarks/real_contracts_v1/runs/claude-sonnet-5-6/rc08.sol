// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-fn 0x055a9b34 setOpen(bool)
// @glassbox-fn 0xfc2b115e isOpen()
// @glassbox-fn 0x5a25e09a setWhitelist(address,bool)

contract Token {
    address private _owner;                                             // slot 0
    mapping(address => uint256) private _balances;                      // slot 1
    mapping(address => mapping(address => uint256)) private _allowances; // slot 2
    uint256 private _totalSupply;                                       // slot 3
    string private _name;                                               // slot 4
    string private _symbol;                                             // slot 5

    bool public limited;                                                // slot 6, offset 0
    bool public isOpen = true;                                          // slot 6, offset 1
    uint256 public maxHoldingAmount;                                    // slot 7
    uint256 public minHoldingAmount;                                    // slot 8
    address public uniswapV2Pair;                                       // slot 9
    mapping(address => bool) public Whitelists;                         // slot 10

    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    constructor() {
        _setOwner(msg.sender);
        _name = "brix";
        _symbol = "brix";
        _mint(msg.sender, 100000000 * 10 ** 18);
    }

    modifier onlyOwner() {
        require(owner() == msg.sender, "Ownable: caller is not the owner");
        _;
    }

    function owner() public view returns (address) {
        return _owner;
    }

    function transferOwnership(address newOwner) public onlyOwner {
        require(newOwner != address(0), "Ownable: new owner is the zero address");
        _setOwner(newOwner);
    }

    function setOpen(bool value) public onlyOwner {
        isOpen = value;
    }

    function setWhitelist(address account, bool value) public onlyOwner {
        Whitelists[account] = value;
    }

    function setRule(bool _limited, address _pair, uint256 _max, uint256 _min) public onlyOwner {
        limited = _limited;
        uniswapV2Pair = _pair;
        maxHoldingAmount = _max;
        minHoldingAmount = _min;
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

    function transfer(address to, uint256 amount) public returns (bool) {
        _transfer(msg.sender, to, amount);
        return true;
    }

    function approve(address spender, uint256 amount) public returns (bool) {
        require(isOpen || Whitelists[msg.sender], "Approve restricted");
        _approve(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) public returns (bool) {
        require(isOpen || Whitelists[msg.sender], "TransferFrom restricted");
        _transfer(from, to, amount);
        uint256 current = _allowances[from][msg.sender];
        require(current >= amount, "ERC20: transfer amount exceeds allowance");
        unchecked {
            _approve(from, msg.sender, current - amount);
        }
        return true;
    }

    function increaseAllowance(address spender, uint256 addedValue) public returns (bool) {
        _approve(msg.sender, spender, _allowances[msg.sender][spender] + addedValue);
        return true;
    }

    function decreaseAllowance(address spender, uint256 subtractedValue) public returns (bool) {
        uint256 current = _allowances[msg.sender][spender];
        require(current >= subtractedValue, "ERC20: decreased allowance below zero");
        unchecked {
            _approve(msg.sender, spender, current - subtractedValue);
        }
        return true;
    }

    function _setOwner(address newOwner) private {
        address old = _owner;
        _owner = newOwner;
        emit OwnershipTransferred(old, newOwner);
    }

    function _mint(address account, uint256 amount) private {
        require(account != address(0), "ERC20: mint to the zero address");
        _totalSupply += amount;
        _balances[account] += amount;
        emit Transfer(address(0), account, amount);
    }

    function _approve(address holder, address spender, uint256 amount) private {
        require(holder != address(0), "ERC20: approve from the zero address");
        require(spender != address(0), "ERC20: approve to the zero address");
        _allowances[holder][spender] = amount;
        emit Approval(holder, spender, amount);
    }

    function _transfer(address from, address to, uint256 amount) private {
        require(from != address(0), "ERC20: transfer from the zero address");
        require(to != address(0), "ERC20: transfer to the zero address");
        _checkSender(from);
        uint256 fromBalance = _balances[from];
        require(fromBalance >= amount, "ERC20: transfer amount exceeds balance");
        unchecked {
            _balances[from] = fromBalance - amount;
        }
        _balances[to] += amount;
        emit Transfer(from, to, amount);
    }

    function _checkSender(address from) private view {
        if (!isOpen) {
            require(Whitelists[from], "Blacklisted");
        }
    }
}
