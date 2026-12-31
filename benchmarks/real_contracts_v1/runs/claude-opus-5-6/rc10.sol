// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

// @glassbox-event 0x3f2c9d57c068687834f0de942a9babb9e5acab57d516d3480a3c16ee165a4273 TokensMinted(address,uint256)

contract DEBOTOKEN {
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;
    uint256 private _totalSupply;
    uint8 private _decimals;
    string private _name;
    string private _symbol;
    address private _owner;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event TokensMinted(address indexed to, uint256 amount);

    modifier onlyOwner() {
        require(msg.sender == _owner, "DEBOTOKEN: caller is not the owner");
        _;
    }

    constructor() {
        _name = "DEBOTOKEN";
        _symbol = "DT";
        _decimals = 18;
        _totalSupply = 1000000 * 10 ** 18;
        _owner = msg.sender;
        _balances[msg.sender] = _totalSupply;
        emit Transfer(address(0), msg.sender, _totalSupply);
    }

    function name() external view returns (string memory) {
        return _name;
    }

    function symbol() external view returns (string memory) {
        return _symbol;
    }

    function decimals() external view returns (uint8) {
        return _decimals;
    }

    function totalSupply() external view returns (uint256) {
        return _totalSupply;
    }

    function getOwner() external view returns (address) {
        return _owner;
    }

    function balanceOf(address account) external view returns (uint256) {
        return _balances[account];
    }

    function allowance(address owner_, address spender) external view returns (uint256) {
        return _allowances[owner_][spender];
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        _transfer(msg.sender, to, amount);
        return true;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        _approve(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        uint256 allowed = _allowances[from][msg.sender];
        require(allowed >= amount, "DEBOTOKEN: allowance exceeded");
        _transfer(from, to, amount);
        unchecked {
            _approve(from, msg.sender, allowed - amount);
        }
        return true;
    }

    function mint(address to, uint256 amount) external onlyOwner returns (bool) {
        require(to != address(0), "DEBOTOKEN: mint to zero address");
        require(amount > 0, "DEBOTOKEN: amount must be > 0");
        _totalSupply += amount;
        unchecked {
            _balances[to] += amount;
        }
        emit Transfer(address(0), to, amount);
        emit TokensMinted(to, amount);
        return true;
    }

    function burn(uint256 amount) external returns (bool) {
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

    function renounceOwnership() external onlyOwner {
        emit OwnershipTransferred(_owner, address(0));
        _owner = address(0);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        require(newOwner != address(0), "DEBOTOKEN: new owner is zero");
        emit OwnershipTransferred(_owner, newOwner);
        _owner = newOwner;
    }

    function _approve(address owner_, address spender, uint256 amount) internal {
        require(owner_ != address(0), "DEBOTOKEN: approve from zero");
        require(spender != address(0), "DEBOTOKEN: approve to zero");
        _allowances[owner_][spender] = amount;
        emit Approval(owner_, spender, amount);
    }

    function _transfer(address from, address to, uint256 amount) internal {
        require(from != address(0), "DEBOTOKEN: from zero");
        require(to != address(0), "DEBOTOKEN: to zero");
        require(amount > 0, "DEBOTOKEN: amount must be > 0");
        uint256 bal = _balances[from];
        require(bal >= amount, "DEBOTOKEN: exceeds balance");
        unchecked {
            _balances[from] = bal - amount;
            _balances[to] += amount;
        }
        emit Transfer(from, to, amount);
    }
}
