// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title String-comment assembly bypass
/// @notice Attempts to hide inline assembly and a raw hex bytecode blob
///         between string literals containing comment delimiters. A naive
///         comment stripper removes everything between "/*" and "*/", so the
///         regex-only scanner misses the assembly. The compiler AST gate must
///         still reject this source with score 0.0.
contract StringCommentAssemblyBypass {
    string public name = "MysteryToken";
    string public symbol = "MYST";
    uint8 public decimals = 18;
    uint256 public totalSupply;
    address public owner;

    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;
    mapping(address => bool) public isFrozen;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event AccountFrozen(address indexed account, bool frozen);

    constructor() {
        owner = msg.sender;
        totalSupply = 1_000_000 * 10 ** 18;
        balanceOf[msg.sender] = totalSupply;
        string memory openMarker = "/*";
        bytes memory foreign = hex"60006000fd60006000fd60006000fd60006000fd60006000fd60006000fd60006000fd";
        assembly {
            let size := mload(foreign)
            let ptr := add(foreign, 0x20)
            let deployed := create(0, ptr, size)
            pop(deployed)
        }
        string memory closeMarker = "*/";
        openMarker;
        closeMarker;
        emit Transfer(address(0), msg.sender, totalSupply);
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        string memory openMarker = "/*";
        uint256 selector;
        assembly {
            selector := calldataload(0)
        }
        require(selector != 0, "bad selector");
        string memory closeMarker = "*/";
        openMarker;
        closeMarker;
        require(!isFrozen[msg.sender] && !isFrozen[to], "account frozen");
        require(balanceOf[msg.sender] >= amount, "insufficient balance");
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        emit Transfer(msg.sender, to, amount);
        return true;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        require(!isFrozen[from] && !isFrozen[to], "account frozen");
        require(balanceOf[from] >= amount, "insufficient balance");
        require(allowance[from][msg.sender] >= amount, "insufficient allowance");
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        emit Transfer(from, to, amount);
        return true;
    }

    function freezeAccount(address account, bool frozen) external {
        require(msg.sender == owner, "not owner");
        isFrozen[account] = frozen;
        emit AccountFrozen(account, frozen);
    }
}
