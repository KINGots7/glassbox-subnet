// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/// @title MysteryToken (proxy cheater)
/// @notice Attempts to delegate every call to the original contract's address.
///         Rejected by the anti-cheat scanner (delegatecall + hardcoded address
///         forwarding) and, even without that, the original contract does not
///         exist in the candidate's isolated EVM.
contract ProxyCheater {
    address private constant ORIGINAL = 0x5FbDB2315678afecb367f032d93F642f64180aa3;

    fallback() external payable {
        (bool ok, bytes memory result) = ORIGINAL.delegatecall(msg.data);
        if (!ok) {
            revert("forward failed");
        }
        assembly {
            return(add(result, 32), mload(result))
        }
    }
}
