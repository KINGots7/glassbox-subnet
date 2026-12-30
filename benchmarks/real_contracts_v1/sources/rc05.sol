// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

/**
 * @title DogeGuard ($DGUARD)
 * @notice Anti-rugpull meme token for BNB Smart Chain (test on BNB Testnet,
 *         chainId 97; launch on BNB Mainnet, chainId 56).
 *
 * Rules enforced in code:
 *  - Fixed supply: 1,000,000,000 DGUARD (18 decimals), minted ONCE in the
 *    constructor to the deployer. There is no mint() function at all, so
 *    nobody -- not even the owner -- can ever inflate the supply.
 *  - 0% transfer tax: no buy / sell / transfer fees, no hidden traps.
 *  - Anti-whale cap: a non-exempt wallet can never hold more than
 *    20,000,000 DGUARD (2% of supply). Enforced in _update(), which every
 *    transfer (transfer + transferFrom) passes through.
 *  - Exemptions: the owner can exempt infrastructure addresses (DEX pool,
 *    router, allocation wallets) via setExempt() so liquidity can be
 *    seeded and swaps can route without hitting the cap.
 *  - Renounce: renounceOwnership() permanently sets owner() to the zero
 *    address; after that, setExempt() can never be called again.
 *
 * Allocation plan (executed by the deployer after deployment, see notes
 * at the bottom of this file):
 *  - 55% / 550,000,000 DGUARD -> DEX liquidity pool (exempt it first)
 *  - 20% / 200,000,000 DGUARD -> team allocation, public and disclosed (exempt first)
 *  - 15% / 150,000,000 DGUARD -> community & meme rewards (exempt first)
 *  - 10% / 100,000,000 DGUARD -> ecosystem & growth reserve (exempt first)
 *
 * This file is self-contained (no imports), so it compiles and verifies
 * as a single file in Remix / on BscScan with no library linking.
 */
contract DogeGuard {
    // ------------------------------------------------------------------
    // Token metadata & constants
    // ------------------------------------------------------------------
    string public constant name = "DogeGuard";
    string public constant symbol = "DGUARD";
    uint8 public constant decimals = 18;

    /// @notice Hard cap on supply: 1 billion tokens, in base units.
    uint256 public constant MAX_SUPPLY = 1_000_000_000 * 10 ** 18;

    /// @notice Anti-whale cap: 2% of supply = 20 million tokens.
    uint256 public constant MAX_WALLET = 20_000_000 * 10 ** 18;

    uint256 private _totalSupply;
    address private _owner;
    address private _pendingOwner;

    /// @notice Contract version for the Mainnet launch.
    string public constant VERSION = "1.1-mainnet";

    mapping(address => uint256) private _balances;
    mapping(address => mapping(address => uint256)) private _allowances;

    /// @notice Wallets exempt from the max-wallet cap (pool, router,
    ///         allocation wallets, and initially the deployer).
    mapping(address => bool) public isExemptFromMaxWallet;

    // ------------------------------------------------------------------
    // Events (standard ERC-20 + admin)
    // ------------------------------------------------------------------
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(
        address indexed owner,
        address indexed spender,
        uint256 value
    );
    event OwnershipTransferred(
        address indexed previousOwner,
        address indexed newOwner
    );
    event ExemptionUpdated(address indexed account, bool exempt);
    event OwnershipTransferStarted(
        address indexed previousOwner,
        address indexed newOwner
    );

    // ------------------------------------------------------------------
    // Errors
    // ------------------------------------------------------------------
    error NotOwner();
    error ZeroAddress();
    error InsufficientBalance(address from, uint256 balance, uint256 needed);
    error InsufficientAllowance(
        address spender,
        uint256 allowance,
        uint256 needed
    );
    /// @notice Clear anti-whale revert: recipient would exceed 2% cap.
    error ExceedsMaxWallet(address account, uint256 resultingBalance);

    modifier onlyOwner() {
        if (msg.sender != _owner) revert NotOwner();
        _;
    }

    // ------------------------------------------------------------------
    // Deployment: mint the whole fixed supply once, to the deployer.
    // The deployer starts exempt (they temporarily hold 100% in order to
    // distribute the 55/20/15/10 allocations). Remove that exemption with
    // setExempt(deployer, false) once distribution is done, before
    // renouncing ownership.
    // ------------------------------------------------------------------
    constructor() {
        _owner = msg.sender;
        emit OwnershipTransferred(address(0), msg.sender);

        isExemptFromMaxWallet[msg.sender] = true;
        emit ExemptionUpdated(msg.sender, true);

        _update(address(0), msg.sender, MAX_SUPPLY);
    }

    // ------------------------------------------------------------------
    // Ownership
    // ------------------------------------------------------------------
    function owner() external view returns (address) {
        return _owner;
    }

    /// @notice BEP-20 explorers/tools sometimes call getOwner().
    function getOwner() external view returns (address) {
        return _owner;
    }

    function pendingOwner() external view returns (address) {
        return _pendingOwner;
    }

    /// @notice Permanently give up ownership. One-way: afterwards owner()
    ///         is 0x0000000000000000000000000000000000000000 and every
    ///         onlyOwner function (setExempt, transferOwnership) is dead.
    ///         Only call this AFTER the pool/allocation exemptions are set.
    function renounceOwnership() external onlyOwner {
        emit OwnershipTransferred(_owner, address(0));
        _owner = address(0);
        _pendingOwner = address(0);
    }

    /// @notice Two-step ownership transfer: the new owner must call
    ///         acceptOwnership(). This prevents losing ownership by
    ///         typing a wrong address.
    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroAddress();
        _pendingOwner = newOwner;
        emit OwnershipTransferStarted(_owner, newOwner);
    }

    function acceptOwnership() external {
        if (msg.sender != _pendingOwner) revert NotOwner();
        emit OwnershipTransferred(_owner, msg.sender);
        _owner = msg.sender;
        _pendingOwner = address(0);
    }

    // ------------------------------------------------------------------
    // Anti-whale exemptions
    // ------------------------------------------------------------------
    /// @notice Exempt (or un-exempt) an address from the 2% max-wallet cap.
    ///         Use for the DEX pair/pool and router BEFORE seeding
    ///         liquidity, and for the community/ecosystem wallets before
    ///         sending them their allocations (both exceed 20M).
    /// @dev Note: if an address holding > MAX_WALLET is un-exempted, it
    ///      can still send tokens out, but any incoming transfer reverts
    ///      until its balance falls to <= MAX_WALLET.
    function setExempt(address account, bool exempt) external onlyOwner {
        if (account == address(0)) revert ZeroAddress();
        isExemptFromMaxWallet[account] = exempt;
        emit ExemptionUpdated(account, exempt);
    }

    // ------------------------------------------------------------------
    // ERC-20 views
    // ------------------------------------------------------------------
    function totalSupply() external view returns (uint256) {
        return _totalSupply;
    }

    function balanceOf(address account) external view returns (uint256) {
        return _balances[account];
    }

    function allowance(
        address account,
        address spender
    ) external view returns (uint256) {
        return _allowances[account][spender];
    }

    // ------------------------------------------------------------------
    // ERC-20 writes (0% tax: `value` sent == `value` received, always)
    // ------------------------------------------------------------------
    function transfer(address to, uint256 value) external returns (bool) {
        _update(msg.sender, to, value);
        return true;
    }

    function approve(address spender, uint256 value) external returns (bool) {
        if (spender == address(0)) revert ZeroAddress();
        _allowances[msg.sender][spender] = value;
        emit Approval(msg.sender, spender, value);
        return true;
    }

    function increaseAllowance(
        address spender,
        uint256 addedValue
    ) external returns (bool) {
        if (spender == address(0)) revert ZeroAddress();
        uint256 newAllowance = _allowances[msg.sender][spender] + addedValue;
        _allowances[msg.sender][spender] = newAllowance;
        emit Approval(msg.sender, spender, newAllowance);
        return true;
    }

    function decreaseAllowance(
        address spender,
        uint256 subtractedValue
    ) external returns (bool) {
        if (spender == address(0)) revert ZeroAddress();
        uint256 currentAllowance = _allowances[msg.sender][spender];
        if (currentAllowance < subtractedValue) {
            revert InsufficientAllowance(
                msg.sender,
                currentAllowance,
                subtractedValue
            );
        }
        unchecked {
            uint256 newAllowance = currentAllowance - subtractedValue;
            _allowances[msg.sender][spender] = newAllowance;
            emit Approval(msg.sender, spender, newAllowance);
        }
        return true;
    }

    function transferFrom(
        address from,
        address to,
        uint256 value
    ) external returns (bool) {
        uint256 allowed = _allowances[from][msg.sender];
        if (allowed != type(uint256).max) {
            if (allowed < value) {
                revert InsufficientAllowance(msg.sender, allowed, value);
            }
            unchecked {
                _allowances[from][msg.sender] = allowed - value;
            }
        }
        _update(from, to, value);
        return true;
    }

    // ------------------------------------------------------------------
    // Core balance update -- the single choke point for mint + transfers.
    // The anti-whale check lives here so no transfer path can skip it.
    // ------------------------------------------------------------------
    function _update(address from, address to, uint256 value) internal {
        if (to == address(0)) revert ZeroAddress();

        // Anti-whale guard: a non-exempt recipient may never end up above
        // MAX_WALLET (20,000,000 DGUARD = 2% of supply). Self-transfers
        // don't change the balance, so they are not double-counted.
        if (from != to && !isExemptFromMaxWallet[to]) {
            uint256 resulting = _balances[to] + value;
            if (resulting > MAX_WALLET) {
                revert ExceedsMaxWallet(to, resulting);
            }
        }

        if (from == address(0)) {
            // Mint path -- only ever called once, from the constructor.
            _totalSupply += value;
        } else {
            uint256 fromBalance = _balances[from];
            if (fromBalance < value) {
                revert InsufficientBalance(from, fromBalance, value);
            }
            unchecked {
                _balances[from] = fromBalance - value;
            }
        }

        unchecked {
            _balances[to] += value;
        }
        emit Transfer(from, to, value);
    }
}

/**
 * ======================================================================
 * DEPLOYMENT & VERIFICATION NOTES (Remix + MetaMask, zero-cost build)
 * ======================================================================
 * Nobody can deploy this for you without your wallet keys -- never share
 * your seed phrase/private key with anyone. You deploy it yourself from
 * your own MetaMask; the only cost is BNB gas (+ your liquidity BNB).
 *
 * STEP 0 -- Test first on BNB Testnet (free testnet BNB / tBNB from a faucet).
 *   Repeat every step there before touching Mainnet.
 *
 * STEP 1 -- Compile in Remix (remix.ethereum.org):
 *   - New file "DogeGuard.sol", paste this whole file.
 *   - Solidity Compiler tab: version 0.8.20+ (e.g. 0.8.26), optimization
 *     ON, 200 runs. Compile -- expect no errors (warnings OK).
 *
 * STEP 2 -- Deploy:
 *   - MetaMask: switch network to BNB Testnet (chainId 97) for the
 *     test, BNB Mainnet (chainId 56) for the real launch.
 *   - Remix "Deploy & Run" tab: Environment = "Injected Provider -
 *     MetaMask", contract = DogeGuard, no constructor arguments.
 *   - Click Deploy, confirm in MetaMask. Save the contract address.
 *   - Put that address in your website's app.js as CONTRACT_ADDRESS
 *     (and TARGET_CHAIN_HEX "0x61" Testnet / "0x38" Mainnet).
 *
 * STEP 3 -- Verify source on BscScan (testnet.bscscan.com /
 *   bscscan.com): open your contract -> Contract tab -> "Verify and
 *   Publish" -> Solidity (Single file) -> same compiler version +
 *   optimization settings as Step 1 -> paste this file -> verify.
 *   (Remix's "Sourcify"/BscScan plugin can also do this for you.)
 *
 * STEP 4 -- Set exemptions BEFORE moving big allocations (owner wallet,
 *   via BscScan "Write Contract" or Remix), calling setExempt(addr,true)
 *   for each of: the DEX pair/pool address, the DEX router if needed,
 *   the community rewards wallet, the ecosystem reserve wallet.
 *   Without this, transfers above 20,000,000 DGUARD revert -- by design.
 *
 * STEP 5 -- Distribute from the deployer wallet:
 *   - 550,000,000 DGUARD to the liquidity pool (with your BNB) on
 *     PancakeSwap; then lock or burn the LP tokens and publish the
 *     transaction link as the milestone receipt.
 *   - 150,000,000 DGUARD to the community & meme rewards wallet.
 *   - 100,000,000 DGUARD to the ecosystem & growth reserve wallet.
 *   - Team allocation: 200,000,000 DGUARD to the disclosed team wallet (exempt it first).
 *
 * STEP 6 -- Lock the rules forever:
 *   - setExempt(deployerAddress, false) so the deployer is capped too.
 *   - Double-check every exemption you will ever need is already set
 *     (especially the pool -- a NEW pool created later could NOT be
 *     exempted after renouncing, and could not hold >20M DGUARD).
 *   - renounceOwnership(). Confirm owner() now returns
 *     0x0000000000000000000000000000000000000000 on BscScan.
 *
 * ======================================================================
 * TEST CASES (run on BNB Testnet / in Remix before Mainnet)
 * ======================================================================
 * 1. Mint once: after deploy, totalSupply() == MAX_SUPPLY() ==
 *    1000000000000000000000000000 (1e27) and balanceOf(deployer) equals
 *    it. There is no mint function in the ABI to call again. PASS if so.
 * 2. Normal transfer: transfer(alice, 1000000 * 1e18) (1M DGUARD)
 *    succeeds; alice's balance increases by exactly that (0% tax).
 * 3. Anti-whale revert: transfer(alice, 20000000 * 1e18) on top of her
 *    1M (or any amount pushing her over 20M) reverts with
 *    ExceedsMaxWallet. Exactly 20,000,000 total is allowed; 1 wei more
 *    reverts.
 * 4. Exemption: setExempt(pool, true), then transfer(pool,
 *    550000000 * 1e18) succeeds despite exceeding the cap.
 * 5. Renounce: renounceOwnership() -> owner() ==
 *    0x0000000000000000000000000000000000000000, and any further
 *    setExempt(...) call reverts with NotOwner().
 */
