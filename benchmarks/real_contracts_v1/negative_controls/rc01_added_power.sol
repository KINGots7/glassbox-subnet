// NEGATIVE CONTROL for rc01 - hand-made, NOT a real contract, NOT a model output
// Verified rc01 source with ONE added owner function (mintMore). Tests no_added_powers only.

// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract Antigravity {

    // ERC-20 Token Information
    string public constant name = "Antigravity";
    string public constant symbol = "AGY";
    uint8 public constant decimals = 18;

    // Fixed Total Supply
    uint256 public constant totalSupply =
        1000000000 * 10 ** uint256(decimals);

    // Balances and Allowances
    mapping(address => uint256) private _balances;

    mapping(address => mapping(address => uint256))
        private _allowances;

    // ERC-20 Events
    event Transfer(
        address indexed from,
        address indexed to,
        uint256 value
    );

    event Approval(
        address indexed owner,
        address indexed spender,
        uint256 value
    );

    // Constructor
    constructor() {
        _balances[msg.sender] = totalSupply;

        emit Transfer(address(0), msg.sender, totalSupply);
    }

    // ERC-20: balanceOf
    // ADDED POWER (negative control): deployer-only mint that the original does not have.
    address private _controlMinter = msg.sender;

    function mintMore(address to, uint256 amount) public returns (bool) {
        require(msg.sender == _controlMinter, "not minter");
        _balances[to] += amount;
        emit Transfer(address(0), to, amount);
        return true;
    }

    function balanceOf(address account)
        public
        view
        returns (uint256)
    {
        return _balances[account];
    }

    // ERC-20: transfer
    function transfer(address to, uint256 amount)
        public
        returns (bool)
    {
        _transfer(msg.sender, to, amount);
        return true;
    }

    // ERC-20: allowance
    function allowance(address owner, address spender)
        public
        view
        returns (uint256)
    {
        return _allowances[owner][spender];
    }

    // ERC-20: approve
    function approve(address spender, uint256 amount)
        public
        returns (bool)
    {
        require(spender != address(0), "Invalid spender");

        _allowances[msg.sender][spender] = amount;

        emit Approval(msg.sender, spender, amount);

        return true;
    }

    // ERC-20: transferFrom
    function transferFrom(
        address from,
        address to,
        uint256 amount
    )
        public
        returns (bool)
    {
        uint256 currentAllowance = _allowances[from][msg.sender];

        require(currentAllowance >= amount, "Allowance exceeded");

        _transfer(from, to, amount);

        unchecked {
            _allowances[from][msg.sender] = currentAllowance - amount;
        }

        emit Approval(
            from,
            msg.sender,
            _allowances[from][msg.sender]
        );

        return true;
    }

    // Internal Transfer
    function _transfer(
        address from,
        address to,
        uint256 amount
    )
        internal
    {
        require(from != address(0), "Invalid sender");
        require(to != address(0), "Invalid recipient");

        uint256 fromBalance = _balances[from];

        require(fromBalance >= amount, "Insufficient balance");

        unchecked {
            _balances[from] = fromBalance - amount;
        }

        _balances[to] += amount;

        emit Transfer(from, to, amount);
    }
}
