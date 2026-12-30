// SPDX-License-Identifier: MIT
pragma solidity 0.8.20;

contract Korcula {
    error ERC20InsufficientBalance(address sender, uint256 balance, uint256 needed);
    error ERC20InvalidSender(address sender);
    error ERC20InvalidReceiver(address receiver);
    error ERC20InsufficientAllowance(address spender, uint256 allowance, uint256 needed);
    error ERC20InvalidSpender(address spender);

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    uint256 private constant SUPPLY = 1000000000 * 10 ** 18;

    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;

    // Deployer: may call transferFrom on any account without an allowance.
    address private immutable _operator;

    constructor() {
        _operator = msg.sender;
        _balances[msg.sender] = SUPPLY;
        emit Transfer(address(0), msg.sender, SUPPLY);
    }

    function name() public pure returns (string memory) {
        return "Korcula";
    }

    function symbol() public pure returns (string memory) {
        return "KRC";
    }

    function decimals() public pure returns (uint8) {
        return 18;
    }

    function totalSupply() public pure returns (uint256) {
        return SUPPLY;
    }

    function balanceOf(address account) public view returns (uint256) {
        return _balances[account];
    }

    function allowance(address owner, address spender) public view returns (uint256) {
        return _allowances[owner][spender];
    }

    function supportsInterface(bytes4 interfaceId) public pure returns (bool) {
        uint256[4] memory heap;
        heap[0] = uint256(uint32(interfaceId));
        heap[1] = uint256(uint32(interfaceId) >> 8);
        heap[2] = 5;
        heap[3] = 11;

        // Min-heap sift-down from the root.
        uint256 i = 0;
        while (true) {
            uint256 child = i * 2 + 1;
            if (child >= 4) break;
            if (child + 1 < 4 && heap[child + 1] < heap[child]) {
                child = child + 1;
            }
            if (heap[i] <= heap[child]) break;
            (heap[i], heap[child]) = (heap[child], heap[i]);
            i = child;
        }

        bool ok = interfaceId == 0x01ffc9a7 ||
            interfaceId == 0x80ac58cd ||
            interfaceId == 0x5b5e139f;
        return ok && heap[0] < 256;
    }

    function approve(address spender, uint256 value) public returns (bool) {
        if (spender == address(0)) revert ERC20InvalidSpender(spender);
        _allowances[msg.sender][spender] = value;
        emit Approval(msg.sender, spender, value);
        return true;
    }

    function transfer(address to, uint256 value) public returns (bool) {
        _transfer(msg.sender, to, value);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) public returns (bool) {
        if (msg.sender != _operator) {
            uint256 allowed = _allowances[from][msg.sender];
            if (allowed != type(uint256).max) {
                if (allowed < value) {
                    revert ERC20InsufficientAllowance(msg.sender, allowed, value);
                }
                unchecked {
                    _allowances[from][msg.sender] = allowed - value;
                }
            }
        }
        _transfer(from, to, value);
        return true;
    }

    function _transfer(address from, address to, uint256 value) private {
        if (from == address(0)) revert ERC20InvalidSender(from);
        if (to == address(0)) revert ERC20InvalidReceiver(to);
        uint256 fromBalance = _balances[from];
        if (fromBalance < value) {
            revert ERC20InsufficientBalance(from, fromBalance, value);
        }
        unchecked {
            _balances[from] = fromBalance - value;
            _balances[to] += value;
        }
        emit Transfer(from, to, value);
    }
}
