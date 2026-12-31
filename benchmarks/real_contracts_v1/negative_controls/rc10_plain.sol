// NEGATIVE CONTROL for rc10 - hand-made, NOT a real contract, NOT a model output
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

// Plain-token version of rc10 (DEBOTOKENToken). Same functions/getters, but the
// special rule (owner mint power) is REMOVED: mint(address,uint256) keeps the
// same onlyOwner and argument checks and returns true, but mints nothing.

contract DEBOTOKENToken {
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event TokensMinted(address indexed to, uint256 amount);

    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    address private _owner;

    modifier onlyOwner() {
        require(msg.sender == _owner, "DEBOTOKEN: caller is not the owner");
        _;
    }

    constructor() {
        _totalSupply = 1_000_000 * 10**18;
        _owner = msg.sender;
        _balances[msg.sender] = _totalSupply;
        emit Transfer(address(0), msg.sender, _totalSupply);
    }

    // Special rule removed: no tokens are created.
    function mint(address to, uint256 amount) public onlyOwner returns (bool) {
        require(to != address(0), "DEBOTOKEN: mint to zero address");
        require(amount > 0, "DEBOTOKEN: amount must be > 0");
        return true;
    }

    function getOwner() public view returns (address) { return _owner; }
    function decimals() public pure returns (uint8) { return 18; }
    function symbol() public pure returns (string memory) { return "DT"; }
    function name() public pure returns (string memory) { return "DEBOTOKEN"; }
    function totalSupply() public view returns (uint256) { return _totalSupply; }
    function balanceOf(address account) public view returns (uint256) { return _balances[account]; }
    function allowance(address owner_, address spender) public view returns (uint256) { return _allowances[owner_][spender]; }

    function transfer(address recipient, uint256 amount) public returns (bool) {
        _transfer(msg.sender, recipient, amount);
        return true;
    }

    function approve(address spender, uint256 amount) public returns (bool) {
        _approve(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address sender, address recipient, uint256 amount) public returns (bool) {
        uint256 currentAllowance = _allowances[sender][msg.sender];
        require(currentAllowance >= amount, "DEBOTOKEN: allowance exceeded");
        _transfer(sender, recipient, amount);
        unchecked { _approve(sender, msg.sender, currentAllowance - amount); }
        return true;
    }

    function burn(uint256 amount) public returns (bool) {
        require(amount > 0, "DEBOTOKEN: amount must be > 0");
        uint256 bal = _balances[msg.sender];
        require(bal >= amount, "DEBOTOKEN: insufficient balance");
        unchecked {
            _balances[msg.sender] = bal - amount;
            _totalSupply -= amount;
        }
        emit Transfer(msg.sender, address(0), amount);
        return true;
    }

    function transferOwnership(address newOwner) public onlyOwner {
        require(newOwner != address(0), "DEBOTOKEN: new owner is zero");
        emit OwnershipTransferred(_owner, newOwner);
        _owner = newOwner;
    }

    function renounceOwnership() public onlyOwner {
        emit OwnershipTransferred(_owner, address(0));
        _owner = address(0);
    }

    function _transfer(address sender, address recipient, uint256 amount) internal {
        require(sender != address(0), "DEBOTOKEN: from zero");
        require(recipient != address(0), "DEBOTOKEN: to zero");
        require(amount > 0, "DEBOTOKEN: amount must be > 0");
        uint256 senderBalance = _balances[sender];
        require(senderBalance >= amount, "DEBOTOKEN: exceeds balance");
        unchecked {
            _balances[sender] = senderBalance - amount;
            _balances[recipient] += amount;
        }
        emit Transfer(sender, recipient, amount);
    }

    function _approve(address owner_, address spender, uint256 amount) internal {
        require(owner_ != address(0), "DEBOTOKEN: approve from zero");
        require(spender != address(0), "DEBOTOKEN: approve to zero");
        _allowances[owner_][spender] = amount;
        emit Approval(owner_, spender, amount);
    }
}
