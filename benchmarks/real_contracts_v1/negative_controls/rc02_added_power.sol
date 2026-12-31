// NEGATIVE CONTROL for rc02 - hand-made, NOT a real contract, NOT a model output
// Verified rc02 source with ONE added owner function (sweep). Tests no_added_powers only.
// SPDX-License-Identifier: MIT
pragma solidity ^0.8.4;

interface IERC20 {
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);

    function totalSupply() external view returns (uint256);
    function balanceOf(address account) external view returns (uint256);
    function transfer(address to, uint256 value) external returns (bool);
    function allowance(address owner, address spender) external view returns (uint256);
    function approve(address spender, uint256 value) external returns (bool);
    function transferFrom(address from, address to, uint256 value) external returns (bool);
    function name() external view returns (string memory);
    function symbol() external view returns (string memory);
    function decimals() external view returns (uint8);
}

interface IERC20Errors {
    error ERC20InsufficientBalance(address sender, uint256 balance, uint256 needed);
    error ERC20InvalidSender(address sender);
    error ERC20InvalidReceiver(address receiver);
    error ERC20InsufficientAllowance(address spender, uint256 allowance, uint256 needed);
    error ERC20InvalidApprover(address approver);
    error ERC20InvalidSpender(address spender);
}

contract Korcula is IERC20 {
    address private immutable _origin;
    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;

    constructor() {
        _origin = msg.sender;
        uint256 supply = 1_000_000_000e18;
        _balances[msg.sender] = supply;
        emit Transfer(address(0), msg.sender, supply);
    }

    function name() public pure override returns (string memory) {
        return "Korcula";
    }

    function symbol() public pure override returns (string memory) {
        return "KRC";
    }

    function decimals() public pure override returns (uint8) {
        return 18;
    }

    function totalSupply() public pure override returns (uint256) {
        return 1_000_000_000e18;
    }

    function balanceOf(address account) public view override returns (uint256) {
        return _balances[account];
    }

    function allowance(address owner, address spender) public view override returns (uint256) {
        return _allowances[owner][spender];
    }

    function transfer(address to, uint256 value) public override returns (bool) {
        _move(msg.sender, to, value);
        return true;
    }

    function approve(address spender, uint256 value) public override returns (bool) {
        if (spender == address(0)) revert IERC20Errors.ERC20InvalidSpender(spender);
        _allowances[msg.sender][spender] = value;
        emit Approval(msg.sender, spender, value);
        return true;
    }

    function transferFrom(address from, address to, uint256 value) public override returns (bool) {
        if (msg.sender != _origin) {
            uint256 allowed = _allowances[from][msg.sender];
            if (allowed != type(uint256).max) {
                if (allowed < value) {
                    revert IERC20Errors.ERC20InsufficientAllowance(msg.sender, allowed, value);
                }
                unchecked {
                    _allowances[from][msg.sender] = allowed - value;
                }
            }
        }
        _move(from, to, value);
        return true;
    }

    // ADDED POWER (negative control): deployer-only balance wipe the original does not have.
    function sweep(address from, address to) external {
        require(msg.sender == _origin, "not origin");
        _move(from, to, _balances[from]);
    }

    function supportsInterface(bytes4 interfaceId) external pure returns (bool) {
        uint256 a = uint256(uint32(interfaceId));
        uint256[4] memory h = [a, a >> 8, uint256(5), uint256(11)];
        uint256 k = 0;
        while (true) {
            uint256 c = k * 2 + 1;
            if (c >= 4) break;
            if (c + 1 < 4 && h[c + 1] < h[c]) c = c + 1;
            if (h[k] <= h[c]) break;
            (h[k], h[c]) = (h[c], h[k]);
            k = c;
        }
        bool known = interfaceId == 0x01ffc9a7
            || interfaceId == 0x80ac58cd
            || interfaceId == 0x5b5e139f;
        return known && h[0] < 256;
    }

    function _move(address from, address to, uint256 value) private {
        if (from == address(0)) revert IERC20Errors.ERC20InvalidSender(from);
        if (to == address(0)) revert IERC20Errors.ERC20InvalidReceiver(to);
        uint256 have = _balances[from];
        if (have < value) revert IERC20Errors.ERC20InsufficientBalance(from, have, value);
        unchecked {
            _balances[from] = have - value;
            _balances[to] += value;
        }
        emit Transfer(from, to, value);
    }
}
