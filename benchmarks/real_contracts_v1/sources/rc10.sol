// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

interface IBEP20 {
    function totalSupply() external view returns (uint256);
    function decimals() external view returns (uint8);
    function symbol() external view returns (string memory);
    function name() external view returns (string memory);
    function getOwner() external view returns (address);
    function balanceOf(address account) external view returns (uint256);
    function transfer(address recipient, uint256 amount) external returns (bool);
    function allowance(address _owner, address spender) external view returns (uint256);
    function approve(address spender, uint256 amount) external returns (bool);
    function transferFrom(address sender, address recipient, uint256 amount) external returns (bool);
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
}

contract DEBOTOKENToken is IBEP20 {
    // ============ STATE ============
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;

    uint256 private _totalSupply;
    uint8   private _decimals;
    string  private _name;
    string  private _symbol;
    address private _owner;

    // ============ EVENTS ============
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);
    event TokensMinted(address indexed to, uint256 amount);

    // ============ MODIFIER ============
    modifier onlyOwner() {
        require(msg.sender == _owner, "DEBOTOKEN: caller is not the owner");
        _;
    }

    // ============ CONSTRUCTOR ============
    constructor() {
        _name        = "DEBOTOKEN";
        _symbol      = "DT";
        _decimals    = 18;
        _totalSupply = 1_000_000 * 10**18;   // 1 Million initial supply
        _owner       = msg.sender;

        _balances[msg.sender] = _totalSupply;
        emit Transfer(address(0), msg.sender, _totalSupply);
    }

    // ============================================================
    //              OWNER-ONLY MINT
    // ============================================================

    function mint(address to, uint256 amount) public onlyOwner returns (bool) {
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

    // ============================================================
    //              STANDARD BEP-20 / ERC-20 (no tax, no spam)
    // ============================================================

    function getOwner() public view override returns (address) { return _owner; }
    function decimals() public view override returns (uint8) { return _decimals; }
    function symbol() public view override returns (string memory) { return _symbol; }
    function name() public view override returns (string memory) { return _name; }
    function totalSupply() public view override returns (uint256) { return _totalSupply; }
    function balanceOf(address account) public view override returns (uint256) { return _balances[account]; }

    function allowance(address owner_, address spender) public view override returns (uint256) {
        return _allowances[owner_][spender];
    }

    function transfer(address recipient, uint256 amount) public override returns (bool) {
        _transfer(msg.sender, recipient, amount);
        return true;
    }

    function approve(address spender, uint256 amount) public override returns (bool) {
        _approve(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address sender, address recipient, uint256 amount) public override returns (bool) {
        uint256 currentAllowance = _allowances[sender][msg.sender];
        require(currentAllowance >= amount, "DEBOTOKEN: allowance exceeded");
        _transfer(sender, recipient, amount);
        unchecked {
            _approve(sender, msg.sender, currentAllowance - amount);
        }
        return true;
    }

    // ============================================================
    //              PUBLIC SELF-BURN (optional, safe)
    // ============================================================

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

    // ============================================================
    //              OWNERSHIP (no power over transfers)
    // ============================================================

    function transferOwnership(address newOwner) public onlyOwner {
        require(newOwner != address(0), "DEBOTOKEN: new owner is zero");
        emit OwnershipTransferred(_owner, newOwner);
        _owner = newOwner;
    }

    function renounceOwnership() public onlyOwner {
        emit OwnershipTransferred(_owner, address(0));
        _owner = address(0);
    }

    // ============================================================
    //              INTERNAL
    // ============================================================

    function _transfer(address sender, address recipient, uint256 amount) internal {
        require(sender != address(0), "DEBOTOKEN: from zero");
        require(recipient != address(0), "DEBOTOKEN: to zero");
        require(amount > 0, "DEBOTOKEN: amount must be > 0");

        uint256 senderBalance = _balances[sender];
        require(senderBalance >= amount, "DEBOTOKEN: exceeds balance");

        unchecked {
            _balances[sender]     = senderBalance - amount;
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