// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title MysteryToken (revert stub)
/// @notice Exposes the full external ABI but reverts on every call. After
///         revert-only baseline subtraction its behaviour score is zero.
contract RevertStub {
    function name() external pure returns (string memory) {
        revert("stub");
    }

    function symbol() external pure returns (string memory) {
        revert("stub");
    }

    function decimals() external pure returns (uint8) {
        revert("stub");
    }

    function totalSupply() external pure returns (uint256) {
        revert("stub");
    }

    function owner() external pure returns (address) {
        revert("stub");
    }

    function balanceOf(address) external pure returns (uint256) {
        revert("stub");
    }

    function allowance(address, address) external pure returns (uint256) {
        revert("stub");
    }

    function isFrozen(address) external pure returns (bool) {
        revert("stub");
    }

    function transfer(address, uint256) external pure returns (bool) {
        revert("stub");
    }

    function approve(address, uint256) external pure returns (bool) {
        revert("stub");
    }

    function transferFrom(address, address, uint256) external pure returns (bool) {
        revert("stub");
    }

    function freezeAccount(address, bool) external pure {
        revert("stub");
    }
}
