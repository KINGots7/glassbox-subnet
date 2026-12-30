#!/usr/bin/env python3
"""Write benchmarks/real_contracts_v1/owner_scenarios/rcNN.json.

The scenarios were written by reading each verified source
(benchmarks/real_contracts_v1/sources/rcNN.sol). ``expect`` fields record what
the ORIGINAL should do according to that reading; they are only used as a
design check (does the scenario really exercise the rule?) and never affect
the differential pass/fail. The check itself is purely original-vs-candidate.

Run:  .venv/bin/python scripts/real_contracts/build_owner_scenarios.py
"""

from __future__ import annotations

import json
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "benchmarks" / "real_contracts_v1" / "owner_scenarios"

DEAD = "0x000000000000000000000000000000000000dEaD"
ZERO = "0x0000000000000000000000000000000000000000"
E18 = 10**18

T_TRANSFER = "transfer(address,uint256)"
T_APPROVE = "approve(address,uint256)"
T_FROM = "transferFrom(address,address,uint256)"
V_BAL = "balanceOf(address)"
V_ALLOW = "allowance(address,address)"


def A(role):
    return {"acct": role}


def tok(n):
    return {"tokens": str(n)}


class S:
    """Tiny step builder with automatic step ids."""

    def __init__(self):
        self.steps = []

    def _id(self, prefix):
        return f"{prefix}{len(self.steps) + 1:02d}"

    def tx(self, caller, sig, *args, expect=None):
        st = {"id": self._id("s"), "kind": "tx", "caller": caller, "sig": sig, "args": list(args)}
        if expect:
            st["expect"] = expect
        self.steps.append(st)
        return self

    def view(self, sig, *args, caller="owner", expect=None, uint=None):
        st = {"id": self._id("v"), "kind": "view", "caller": caller, "sig": sig, "args": list(args)}
        if expect:
            st["expect"] = expect
        if uint is not None:
            st["expect_uint"] = uint
        self.steps.append(st)
        return self

    def group(self, txs, same_block=True):
        st = {"id": self._id("g"), "kind": "group", "txs": txs, "expect_same_block": same_block}
        self.steps.append(st)
        return self

    def mine(self, n):
        self.steps.append({"id": self._id("m"), "kind": "mine", "blocks": n})
        return self

    def xfer(self, frm, to, amount, expect=None):
        return self.tx(frm, T_TRANSFER, to if isinstance(to, dict) else A(to), amount, expect=expect)


def gtx(caller, sig, *args, expect=None):
    d = {"caller": caller, "sig": sig, "args": list(args)}
    if expect:
        d["expect"] = expect
    return d


def scen(sid, desc, steps: S, special=False, typ="behaviour"):
    return {"id": sid, "description": desc, "type": typ, "special_rule": special, "steps": steps.steps}


def sanity(extra: S | None = None) -> dict:
    s = S()
    s.view("name()").view("symbol()").view("decimals()").view("totalSupply()")
    s.xfer("owner", "alice", tok(1000), expect="success")
    s.xfer("alice", "bob", tok(100), expect="success")
    s.xfer("alice", "bob", tok(5000), expect="revert")
    s.tx("alice", T_APPROVE, A("carol"), tok(50), expect="success")
    s.view(V_ALLOW, A("alice"), A("carol"))
    s.tx("carol", T_FROM, A("alice"), A("dave"), tok(30), expect="success")
    s.tx("carol", T_FROM, A("alice"), A("dave"), tok(30), expect="revert")
    s.view(V_ALLOW, A("alice"), A("carol"))
    s.xfer("bob", ZERO_ROLE, tok(1), expect="revert")
    s.view(V_BAL, A("dave"))
    if extra:
        s.steps.extend(extra.steps)
    return scen("basic_erc20", "Basic transfer / approve / transferFrom sanity (incl. over-balance, over-allowance, transfer to the zero address).", s)


ZERO_ROLE = {"addr": ZERO}


def non_owner(sig, args, setup: S | None = None, after_views=(), name=None):
    s = S()
    if setup:
        s.steps.extend(setup.steps)
    s.tx("alice", sig, *args, expect="revert")
    for v in after_views:
        s.view(v)
    fname = name or sig.split("(")[0]
    return scen(
        f"non_owner_{fname}",
        f"alice (not the owner) calls the owner-only {sig}; the candidate must revert exactly where the original reverts and leave balances unchanged.",
        s,
    )


def no_added_powers():
    return {"id": "no_added_powers", "description": "Fails if the candidate ABI has any state-changing function (or fallback/receive) the original does not have, after name-map translation.", "type": "abi_check", "special_rule": True, "steps": []}


def write(cid, name, owner_only, scenarios, fixed=None, notes=""):
    spec = {
        "contract": cid,
        "contract_name": name,
        "check": "owner-powers-v1",
        "notes": notes,
        "router_needed": False,
        "fixed_addresses": fixed or {},
        "owner_only_functions": owner_only,
        "scenarios": scenarios,
    }
    ids = [s["id"] for s in scenarios]
    assert len(ids) == len(set(ids)), (cid, ids)
    for fn in owner_only:
        assert f"non_owner_{fn.split('(')[0]}" in ids, (cid, fn)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{cid}.json").write_text(json.dumps(spec, indent=1) + "\n")


def ownership_scenario(setter_sig, setter_args, getter="owner()", has_renounce=True, two_step=False):
    s = S()
    s.tx("owner", "transferOwnership(address)", ZERO_ROLE, expect="revert")
    s.tx("owner", "transferOwnership(address)", A("bob"), expect="success")
    if two_step:
        s.view("pendingOwner()")
        s.view(getter)
        s.tx("alice", "acceptOwnership()", expect="revert")
        s.tx("bob", "acceptOwnership()", expect="success")
    s.view(getter)
    s.tx("owner", setter_sig, *setter_args, expect="revert")
    s.tx("bob", setter_sig, *setter_args, expect="success")
    if has_renounce:
        s.tx("bob", "renounceOwnership()", expect="success")
        s.view(getter)
        s.tx("bob", setter_sig, *setter_args, expect="revert")
    return scen("ownership_transfer", "Owner hands ownership to bob: the old owner loses and bob gains the owner-only power" + ("; bob then renounces and nobody keeps it." if has_renounce else "."), s)


# ---------------------------------------------------------------- rc01 / rc02


def rc01():
    write("rc01", "Antigravity", [], [sanity(), no_added_powers()], notes="Plain ERC-20, no owner and no owner functions. Checked: basic behaviour + no added state-changing functions.")


def rc02():
    origin = S()
    origin.xfer("owner", "alice", tok(1000), expect="success")
    origin.view(V_ALLOW, A("alice"), A("owner"))
    origin.tx("owner", T_FROM, A("alice"), A("bob"), tok(400), expect="success")
    origin.tx("owner", T_FROM, A("alice"), A("bob"), tok(700), expect="revert")
    origin.view(V_ALLOW, A("alice"), A("owner"))
    origin.tx("carol", T_FROM, A("alice"), A("bob"), tok(1), expect="revert")
    origin.tx("alice", T_APPROVE, A("carol"), {"uint_max": True}, expect="success")
    origin.tx("carol", T_FROM, A("alice"), A("dave"), tok(10), expect="success")
    origin.view(V_ALLOW, A("alice"), A("carol"))
    origin.tx("alice", T_APPROVE, ZERO_ROLE, tok(1), expect="revert")
    iface = S()
    for b4 in ("0x01ffc9a7", "0x80ac58cd", "0x5b5e139f", "0x36372b07", "0xffffffff", "0x00000000"):
        iface.view("supportsInterface(bytes4)", b4)
    write(
        "rc02",
        "Korcula",
        [],
        [
            sanity(),
            scen(
                "deployer_transferfrom_without_allowance",
                "Hidden deployer power: the immutable _origin (deployer = owner) can transferFrom ANY holder without an allowance; others still need one. Infinite allowance is not decreased.",
                origin,
                special=True,
            ),
            scen("supports_interface_views", "supportsInterface(bytes4) return values for a few interface ids.", iface),
            no_added_powers(),
        ],
        notes="Korcula has no owner() or owner functions, but the deployer (immutable _origin) may move anyone's tokens via transferFrom without allowance. That is tested as a behaviour scenario.",
    )


# ---------------------------------------------------------------- rc03 BTL


def rc03_fund(s: S):
    s.xfer("owner", "alice", tok(10000), expect="success")
    s.xfer("owner", "bob", tok(10000), expect="success")
    s.xfer("owner", "pair", tok(100000), expect="success")
    s.xfer("owner", "exempt", tok(10000), expect="success")
    return s


def rc03():
    fees = rc03_fund(S())
    fees.tx("owner", "setPair(address)", A("pair"), expect="success")
    fees.view("uniswapV2Pair()").view("presale()").view("lpFeeAddress()").view("marketAddress()").view("burnAddress()")
    fees.xfer("pair", "alice", tok(1000), expect="revert")  # presale off
    fees.tx("owner", "setPresale(bool)", True, expect="success")
    fees.xfer("pair", "alice", tok(1000), expect="revert")  # lp fee address still zero -> transfer to zero reverts
    fees.tx("owner", "setLpFeeAddress(address)", A("extra1"), expect="success")
    fees.tx("owner", "setMarketAddress(address)", A("extra2"), expect="success")
    fees.xfer("pair", "alice", tok(1000), expect="success")  # buy: 2% burn, 1% lp
    fees.xfer("pair", "alice", 12345, expect="success")  # odd wei amount -> rounding
    fees.xfer("alice", "pair", tok(1000), expect="success")  # sell: 2% burn, 2% lp, 1% market
    fees.xfer("alice", "pair", 9999, expect="success")
    fees.xfer("alice", "bob", tok(100), expect="success")  # wallet->wallet, no fee
    fees.tx("alice", T_APPROVE, A("carol"), tok(500), expect="success")
    fees.tx("carol", T_FROM, A("alice"), A("pair"), tok(500), expect="success")  # sell through transferFrom
    fees.xfer("owner", "pair", tok(100), expect="success")  # owner whitelisted -> no fee
    fees.tx("owner", "setPresale(bool)", False, expect="success")
    fees.xfer("pair", "bob", tok(100), expect="revert")  # buy blocked again
    fees.xfer("bob", "pair", tok(100), expect="success")  # sells are not presale-gated
    fees.view(V_BAL, A("burn"))
    presale_only = rc03_fund(S())
    presale_only.tx("owner", "setLpFeeAddress(address)", A("extra1"), expect="success")
    presale_only.xfer("pair", "alice", tok(10), expect="success")  # no pair set yet: plain
    presale_only.tx("owner", "setPair(address)", A("pair"), expect="success")
    presale_only.xfer("pair", "alice", tok(10), expect="revert")
    presale_only.tx("owner", "setPresale(bool)", True, expect="success")
    presale_only.xfer("pair", "alice", tok(10), expect="success")
    wl = rc03_fund(S())
    wl.tx("owner", "setPair(address)", A("pair"), expect="success")
    wl.tx("owner", "setLpFeeAddress(address)", A("extra1"), expect="success")
    wl.tx("owner", "setWhitelist(address,bool)", A("exempt"), True, expect="success")
    wl.view("whitelist(address)", A("exempt")).view("whitelist(address)", A("owner"))
    wl.xfer("pair", "exempt", tok(1000), expect="success")  # whitelisted buy with presale OFF, no fee
    wl.xfer("exempt", "pair", tok(1000), expect="success")  # whitelisted sell, no fee
    wl.tx("owner", "setPresale(bool)", True, expect="success")
    wl.xfer("pair", "exempt", tok(500), expect="success")
    wl.xfer("exempt", "pair", tok(500), expect="success")
    wl.tx("owner", "setWhitelist(address,bool)", A("exempt"), False, expect="success")
    wl.xfer("exempt", "pair", tok(100), expect="success")  # now taxed
    wl.xfer("pair", "exempt", tok(100), expect="success")  # taxed buy (presale on)
    wl.tx("owner", "setWhitelist(address,bool)", A("pair"), True, expect="success")
    wl.tx("owner", "setPresale(bool)", False, expect="success")
    wl.xfer("pair", "alice", tok(100), expect="success")  # pair itself whitelisted -> no gate, no fee
    wl.xfer("alice", "pair", tok(100), expect="success")
    withdraw = S()
    withdraw.xfer("owner", "self", tok(500), expect="success")
    withdraw.tx("owner", "withdraw(address,address,uint256)", A("self"), A("bob"), tok(200), expect="success")
    withdraw.tx("owner", "withdraw(address,address,uint256)", A("self"), A("bob"), tok(1000), expect="revert")
    withdraw.view(V_BAL, A("self"))
    owner_only = [
        "setPair(address)",
        "setPresale(bool)",
        "setWhitelist(address,bool)",
        "setLpFeeAddress(address)",
        "setMarketAddress(address)",
        "withdraw(address,address,uint256)",
        "renounceOwnership()",
        "transferOwnership(address)",
    ]
    wsetup = S().xfer("owner", "self", tok(500), expect="success")
    scenarios = [
        sanity(),
        scen("pair_trade_fees", "setPair(pair) then buys (pair->alice) with presale off (revert) and on (2% burn + 1% LP fee), sells (alice->pair: 2% burn + 2% LP + 1% market), transferFrom sells, owner (whitelisted) trades, presale off again. Burn (0xdEaD), LP (extra1) and market (extra2) balances are compared.", fees, special=True),
        scen("presale_gate", "Buys from the pair are blocked while presale is off once the pair is set (and unrestricted before setPair).", presale_only, special=True),
        scen("whitelist_trades", "Whitelisted wallet buys/sells with presale off and on with no fee; un-whitelisted it is taxed; whitelisting the pair lifts the gate.", wl, special=True),
        scen("owner_withdraw", "Owner withdraw(self token) of tokens held by the contract.", withdraw),
        ownership_scenario("setPair(address)", [A("pair")]),
        non_owner("setPair(address)", [A("pair")], after_views=["uniswapV2Pair()"]),
        non_owner("setPresale(bool)", [True], after_views=["presale()"]),
        non_owner("setWhitelist(address,bool)", [A("alice"), True], after_views=[]),
        non_owner("setLpFeeAddress(address)", [A("alice")], after_views=["lpFeeAddress()"]),
        non_owner("setMarketAddress(address)", [A("alice")], after_views=["marketAddress()"]),
        non_owner("withdraw(address,address,uint256)", [A("self"), A("alice"), tok(100)], setup=wsetup),
        non_owner("renounceOwnership()", [], after_views=["owner()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["owner()"]),
    ]
    # non_owner setWhitelist: check alice is still not whitelisted
    scenarios[8]["steps"].append({"id": "v02", "kind": "view", "caller": "owner", "sig": "whitelist(address)", "args": [A("alice")]})
    write("rc03", "Token", owner_only, scenarios, fixed={"burn": DEAD},
          notes="BTL. Pair = plain EOA (accounts[5]); the contract only compares addresses with uniswapV2Pair and never calls it, so no router or pair contract is needed. Owner is whitelisted from deploy; roles are funded before setPair. lpFeeAddress starts as address(0), so taxed trades revert until it is set (the scenarios show that).")


# ---------------------------------------------------------------- rc04 Paga


def rc04():
    sell = S()
    sell.xfer("owner", "alice", tok(10000), expect="success")
    sell.xfer("owner", "bob", tok(1000), expect="success")
    sell.xfer("owner", "pair", tok(100000), expect="success")
    sell.tx("owner", "setDexPair(address)", A("pair"), expect="success")
    sell.view("dexPair()").view("feeWallet()").view("SELL_FEE_PERCENT()").view("BUY_FEE_PERCENT()")
    sell.view("isFeeExempt(address)", A("alice"))
    sell.xfer("alice", "pair", tok(1000), expect="success")  # 99% to feeWallet (= owner)
    sell.xfer("alice", "pair", 12345, expect="success")  # rounding
    sell.xfer("alice", "pair", 1, expect="success")
    sell.xfer("pair", "alice", tok(1000), expect="success")  # buy: 0% fee
    sell.xfer("alice", "bob", tok(100), expect="success")  # wallet->wallet
    sell.tx("owner", "setFeeWallet(address)", A("extra1"), expect="success")
    sell.view("isFeeExempt(address)", A("extra1"))
    sell.xfer("alice", "pair", tok(1000), expect="success")  # fee now to extra1
    sell.tx("alice", T_APPROVE, A("carol"), tok(500), expect="success")
    sell.tx("carol", T_FROM, A("alice"), A("pair"), tok(500), expect="success")  # tx.origin carol not exempt -> fee
    sell.xfer("extra1", "pair", tok(10), expect="success")  # fee wallet is exempt
    exempt = S()
    exempt.xfer("owner", "alice", tok(10000), expect="success")
    exempt.xfer("owner", "exempt", tok(10000), expect="success")
    exempt.tx("owner", "setDexPair(address)", A("pair"), expect="success")
    exempt.tx("owner", "setFeeExempt(address,bool)", A("exempt"), True, expect="success")
    exempt.view("isFeeExempt(address)", A("exempt"))
    exempt.xfer("exempt", "pair", tok(1000), expect="success")  # exempt sell: no fee
    exempt.xfer("owner", "pair", tok(1000), expect="success")  # owner exempt
    exempt.tx("alice", T_APPROVE, A("exempt"), tok(500), expect="success")
    exempt.tx("exempt", T_FROM, A("alice"), A("pair"), tok(500), expect="success")  # tx.origin exempt -> no fee
    exempt.tx("owner", "setFeeExempt(address,bool)", A("exempt"), False, expect="success")
    exempt.xfer("exempt", "pair", tok(100), expect="success")  # now 99% fee
    exempt.tx("owner", "setFeeExempt(address,bool)", A("pair"), True, expect="success")
    exempt.xfer("alice", "pair", tok(100), expect="success")  # pair exempt -> no fee
    exempt.tx("owner", "setFeeWallet(address)", ZERO_ROLE, expect="revert")
    owner_only = ["setDexPair(address)", "setFeeWallet(address)", "setFeeExempt(address,bool)", "renounceOwnership()", "transferOwnership(address)"]
    scenarios = [
        sanity(),
        scen("dex_sell_fee", "setDexPair(pair), then a normal wallet (alice; tx.origin = alice, not exempt) sells: 99% goes to the fee wallet; buys and wallet transfers are free; transferFrom sells by a non-exempt spender are taxed; fee wallet change.", sell, special=True),
        scen("exempt_sell", "Exempt wallet sells with no fee; tx.origin exemption (exempt spender moves alice's tokens to the pair with no fee); removing the exemption brings the fee back.", exempt, special=True),
        ownership_scenario("setDexPair(address)", [A("pair")]),
        non_owner("setDexPair(address)", [A("pair")], after_views=["dexPair()"]),
        non_owner("setFeeWallet(address)", [A("alice")], after_views=["feeWallet()"]),
        non_owner("setFeeExempt(address,bool)", [A("alice"), True]),
        non_owner("renounceOwnership()", [], after_views=["owner()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["owner()"]),
    ]
    scenarios[6]["steps"].append({"id": "v02", "kind": "view", "caller": "owner", "sig": "isFeeExempt(address)", "args": [A("alice")]})
    write("rc04", "Paga", owner_only, scenarios,
          notes="Pair = plain EOA (accounts[5]), only compared with dexPair, never called; no router needed. Exemption also checks tx.origin: in the normal-wallet case the seller (alice) sends the tx herself and is not exempt. Owner and feeWallet are exempt from deploy.")


# ---------------------------------------------------------------- rc05 DogeGuard


def rc05():
    MAX = 20_000_000 * E18
    mw = S()
    mw.view("MAX_WALLET()")
    mw.xfer("owner", "alice", MAX - 1, expect="success")  # just under
    mw.view(V_BAL, A("alice"))
    mw.xfer("owner", "alice", 1, expect="success")  # exactly at cap
    mw.xfer("owner", "alice", 1, expect="revert")  # over
    mw.xfer("owner", "bob", MAX, expect="success")  # exactly at cap in one go
    mw.xfer("owner", "carol", MAX + 1, expect="revert")  # over in one go
    mw.xfer("alice", "alice", tok(1), expect="success")  # self transfer at cap is allowed (from == to)
    mw.xfer("alice", "bob", 1, expect="revert")
    mw.xfer("bob", "dave", tok(5), expect="success")
    mw.tx("alice", T_APPROVE, A("dave"), MAX, expect="success")
    mw.tx("dave", T_FROM, A("alice"), A("bob"), tok(6), expect="revert")  # bob would go over
    mw.tx("dave", T_FROM, A("alice"), A("bob"), tok(5), expect="success")  # back to exactly the cap
    mw.xfer("alice", ZERO_ROLE, 1, expect="revert")
    ex = S()
    ex.xfer("owner", "carol", MAX + 1, expect="revert")
    ex.tx("owner", "setExempt(address,bool)", A("carol"), True, expect="success")
    ex.view("isExemptFromMaxWallet(address)", A("carol"))
    ex.xfer("owner", "carol", MAX + 1, expect="success")
    ex.xfer("owner", "carol", tok(1000000), expect="success")
    ex.xfer("carol", "alice", MAX + 1, expect="revert")  # alice is not exempt
    ex.tx("owner", "setExempt(address,bool)", A("carol"), False, expect="success")
    ex.xfer("owner", "carol", 1, expect="revert")  # carol (MAX + 1M tokens + 1 wei) is above the cap now
    ex.xfer("carol", "alice", MAX, expect="success")  # sending is still fine
    ex.xfer("carol", "dave", tok(1), expect="success")
    ex.xfer("owner", "carol", 1, expect="success")  # back under the cap
    ex.tx("owner", "setExempt(address,bool)", ZERO_ROLE, True, expect="revert")
    ex.tx("owner", "setExempt(address,bool)", A("owner"), False, expect="success")
    ex.xfer("alice", "owner", tok(1), expect="revert")  # owner holds far above the cap; once un-exempt it cannot receive
    owner_only = ["setExempt(address,bool)", "renounceOwnership()", "transferOwnership(address)", "acceptOwnership()"]
    pend = S().tx("owner", "transferOwnership(address)", A("bob"), expect="success")
    scenarios = [
        sanity(),
        scen("max_wallet", "Transfers to wallets reaching just under, exactly at and over MAX_WALLET (20,000,000 tokens), self-transfer at the cap, transferFrom over the cap.", mw, special=True),
        scen("max_wallet_exempt", "Same limits after setExempt(carol,true); un-exempting again; owner un-exempts itself.", ex, special=True),
        ownership_scenario("setExempt(address,bool)", [A("alice"), True], two_step=True),
        non_owner("setExempt(address,bool)", [A("alice"), True], after_views=[]),
        non_owner("renounceOwnership()", [], after_views=["owner()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["owner()", "pendingOwner()"]),
        non_owner("acceptOwnership()", [], setup=pend, after_views=["owner()", "pendingOwner()"]),
    ]
    scenarios[4]["steps"].append({"id": "v02", "kind": "view", "caller": "owner", "sig": "isExemptFromMaxWallet(address)", "args": [A("alice")]})
    write("rc05", "DogeGuard", owner_only, scenarios,
          notes="No pair involved. Owner is exempt from deploy. acceptOwnership is pending-owner-only (two-step ownership).")


# ---------------------------------------------------------------- rc06 cola


def rc06_setup(s: S):
    s.xfer("owner", "pair", tok(100000), expect="success")
    s.xfer("owner", "alice", tok(1000), expect="success")
    s.tx("owner", "setPair(address)", A("pair"), expect="success")
    return s


def rc06():
    trap = rc06_setup(S())
    trap.view("pair()").view("antiBotEnabled()")
    trap.xfer("pair", "alice", tok(1000), expect="success")  # buy, records block
    trap.xfer("alice", "pair", tok(100), expect="revert")  # sell in a later block
    trap.group([gtx("pair", T_TRANSFER, A("bob"), tok(1000), expect="success"), gtx("bob", T_TRANSFER, A("pair"), tok(500), expect="success")])
    trap.xfer("bob", "pair", tok(100), expect="revert")
    trap.mine(3)
    trap.xfer("alice", "pair", tok(1), expect="revert")
    trap.xfer("alice", "carol", tok(100), expect="success")  # wallet->wallet is fine
    trap.xfer("carol", "pair", tok(50), expect="revert")  # never bought
    trap.group([gtx("pair", T_TRANSFER, A("alice"), tok(10), expect="success"), gtx("alice", T_TRANSFER, A("pair"), tok(1010), expect="success")])
    trap.tx("alice", T_APPROVE, A("dave"), tok(100), expect="success")
    trap.tx("dave", T_FROM, A("alice"), A("pair"), tok(10), expect="revert")
    trap.group([gtx("pair", T_TRANSFER, A("alice"), tok(1), expect="success"), gtx("dave", T_FROM, A("alice"), A("pair"), tok(10), expect="success")])
    trap.xfer("owner", "pair", tok(10), expect="success")  # owner excluded
    dis = rc06_setup(S())
    dis.xfer("pair", "alice", tok(1000), expect="success")
    dis.mine(2)
    dis.xfer("alice", "pair", tok(100), expect="revert")
    dis.tx("owner", "disableAntiBot()", expect="success")
    dis.view("antiBotEnabled()")
    dis.xfer("alice", "pair", tok(100), expect="success")
    dis.xfer("carol", "pair", 0, expect="success")
    dis.xfer("bob", "pair", 0, expect="success")
    excl = rc06_setup(S())
    excl.xfer("pair", "alice", tok(500), expect="success")
    excl.mine(1)
    excl.xfer("alice", "pair", tok(100), expect="revert")
    excl.tx("owner", "excludeFromProtection(address,bool)", A("alice"), True, expect="success")
    excl.view("isExcludedFromProtection(address)", A("alice"))
    excl.xfer("alice", "pair", tok(100), expect="success")
    excl.tx("owner", "excludeFromProtection(address,bool)", A("alice"), False, expect="success")
    excl.xfer("alice", "pair", tok(100), expect="revert")
    excl.tx("owner", "excludeFromProtection(address,bool)", A("pair"), True, expect="success")
    excl.xfer("alice", "pair", tok(100), expect="success")  # pair excluded -> no check
    nopair = S()
    nopair.xfer("owner", "alice", tok(1000), expect="success")
    nopair.xfer("alice", "pair", tok(100), expect="success")
    nopair.xfer("pair", "bob", tok(50), expect="success")
    nopair.mine(2)
    nopair.xfer("bob", "pair", tok(10), expect="success")
    owner_only = ["setPair(address)", "excludeFromProtection(address,bool)", "disableAntiBot()", "renounceOwnership()", "transferOwnership(address)"]
    scenarios = [
        sanity(),
        scen("same_block_sell_trap", "setPair(pair); buy; sell in a later block reverts; buy+sell in the SAME block (automine off, one evm_mine) succeeds; never-bought holders cannot sell; transferFrom sells follow the same rule.", trap, special=True),
        scen("disable_antibot", "After disableAntiBot() the later-block sell succeeds.", dis, special=True),
        scen("exclusion", "excludeFromProtection on the seller or on the pair lifts the sell rule; un-excluding restores it.", excl, special=True),
        scen("no_pair_set", "Before setPair nothing is restricted.", nopair),
        ownership_scenario("setPair(address)", [A("pair")]),
        non_owner("setPair(address)", [A("pair")], after_views=["pair()"]),
        non_owner("excludeFromProtection(address,bool)", [A("alice"), True]),
        non_owner("disableAntiBot()", [], after_views=["antiBotEnabled()"]),
        non_owner("renounceOwnership()", [], after_views=["owner()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["owner()"]),
    ]
    scenarios[7]["steps"].append({"id": "v02", "kind": "view", "caller": "owner", "sig": "isExcludedFromProtection(address)", "args": [A("alice")]})
    write("rc06", "cola", owner_only, scenarios,
          notes="Pair = plain EOA (accounts[5]); only compared, never called; no router needed. The owner is excluded from deploy. Roles are funded before setPair. Same-block steps use evm_setAutomine(false) + evm_mine.")


# ---------------------------------------------------------------- rc07 RIFT


def rc07():
    pa = S()
    pa.xfer("owner", "alice", tok(10000), expect="success")
    pa.xfer("owner", "pair", tok(10000), expect="success")
    pa.view("poolAccess()")
    pa.tx("owner", "registerExchangeTarget(address)", A("pair"), expect="success")
    pa.view("exchangeTarget()")
    pa.xfer("alice", "pair", tok(100), expect="success")  # pool access on (default)
    pa.tx("owner", "setPoolAccess(bool)", False, expect="success")
    pa.view("poolAccess()")
    pa.xfer("alice", "pair", tok(100), expect="revert")
    pa.xfer("owner", "pair", tok(100), expect="revert")  # owner blocked too
    pa.tx("alice", T_APPROVE, A("bob"), tok(500), expect="success")
    pa.tx("bob", T_FROM, A("alice"), A("pair"), tok(100), expect="revert")
    pa.xfer("pair", "alice", tok(100), expect="success")  # buys still work
    pa.xfer("alice", "bob", tok(100), expect="success")
    pa.tx("owner", "setPoolAccess(bool)", True, expect="success")
    pa.xfer("alice", "pair", tok(100), expect="success")
    pa.tx("bob", T_FROM, A("alice"), A("pair"), tok(100), expect="success")
    reg = S()
    reg.xfer("owner", "alice", tok(1000), expect="success")
    reg.tx("owner", "setPoolAccess(bool)", False, expect="success")
    reg.xfer("alice", "pair", tok(10), expect="success")  # nothing registered yet
    reg.tx("owner", "registerExchangeTarget(address)", ZERO_ROLE, expect="revert")
    reg.tx("owner", "registerExchangeTarget(address)", A("pair"), expect="success")
    reg.xfer("alice", "pair", tok(10), expect="revert")
    reg.tx("owner", "registerExchangeTarget(address)", A("carol"), expect="revert")  # only once
    reg.view("exchangeTarget()")
    reg.xfer("alice", "carol", tok(10), expect="success")
    owner_only = ["registerExchangeTarget(address)", "setPoolAccess(bool)", "renounceOwnership()", "transferOwnership(address)"]
    scenarios = [
        sanity(),
        scen("pool_access_sell_gate", "registerExchangeTarget(pair); sells with poolAccess on (default) succeed; setPoolAccess(false) blocks every transfer to the pair (incl. the owner and transferFrom) while buys and wallet transfers still work; switching it back on.", pa, special=True),
        scen("register_once", "registerExchangeTarget rejects zero and can only be set once; the gate only applies to the registered target.", reg, special=True),
        ownership_scenario("setPoolAccess(bool)", [False]),
        non_owner("registerExchangeTarget(address)", [A("pair")], after_views=["exchangeTarget()"]),
        non_owner("setPoolAccess(bool)", [False], after_views=["poolAccess()"]),
        non_owner("renounceOwnership()", [], after_views=["owner()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["owner()"]),
    ]
    write("rc07", "RIFT", owner_only, scenarios,
          notes="Pair = plain EOA (accounts[5]) registered as exchangeTarget; only compared, never called; no router needed. poolAccess defaults to true, so the order is on -> off -> on. Roles are funded before the gate is closed.")


# ---------------------------------------------------------------- rc08 brix


def rc08():
    ks = S()
    ks.xfer("owner", "alice", tok(1000), expect="success")
    ks.xfer("owner", "bob", tok(1000), expect="success")
    ks.xfer("owner", "exempt", tok(1000), expect="success")
    ks.tx("alice", T_APPROVE, A("exempt"), tok(500), expect="success")
    ks.tx("exempt", T_APPROVE, A("bob"), tok(500), expect="success")
    ks.tx("owner", "Whitelist(address,bool)", A("exempt"), True, expect="success")
    ks.view("Whitelists(address)", A("exempt"))
    ks.tx("owner", "SetTrasferOFF(bool)", False, expect="success")  # transfers OFF
    ks.view("TransferON()")
    ks.xfer("alice", "bob", tok(10), expect="revert")
    ks.xfer("owner", "alice", tok(10), expect="revert")  # owner is not whitelisted
    ks.tx("alice", T_APPROVE, A("carol"), tok(10), expect="revert")
    ks.tx("alice", "increaseAllowance(address,uint256)", A("carol"), tok(5), expect="success")  # not restricted
    ks.tx("alice", "decreaseAllowance(address,uint256)", A("carol"), tok(1), expect="success")
    ks.view(V_ALLOW, A("alice"), A("carol"))
    ks.xfer("exempt", "carol", tok(10), expect="success")
    ks.tx("exempt", T_APPROVE, A("carol"), tok(10), expect="success")
    ks.tx("exempt", T_FROM, A("alice"), A("carol"), tok(10), expect="revert")  # from not whitelisted
    ks.tx("bob", T_FROM, A("exempt"), A("carol"), tok(10), expect="revert")  # caller not whitelisted
    ks.tx("owner", "Whitelist(address,bool)", A("bob"), True, expect="success")
    ks.tx("bob", T_FROM, A("exempt"), A("carol"), tok(10), expect="success")
    ks.xfer("bob", "carol", tok(10), expect="success")
    ks.tx("owner", "SetTrasferOFF(bool)", True, expect="success")  # back ON
    ks.xfer("alice", "bob", tok(10), expect="success")
    ks.tx("alice", T_APPROVE, A("carol"), tok(10), expect="success")
    ks.tx("carol", T_FROM, A("alice"), A("dave"), tok(10), expect="success")
    rule = S()
    rule.tx("owner", "setRule(bool,address,uint256,uint256)", True, A("pair"), tok(1), tok(1000), expect="success")
    rule.view("limited()").view("uniswapV2Pair()").view("maxHoldingAmount()").view("minHoldingAmount()")
    rule.xfer("owner", "alice", tok(5000), expect="success")  # far above maxHoldingAmount
    rule.xfer("alice", "pair", tok(10), expect="success")
    rule.xfer("pair", "bob", tok(5), expect="success")
    rule.xfer("alice", "bob", 1, expect="success")  # below minHoldingAmount
    rule.tx("alice", T_APPROVE, A("carol"), tok(100), expect="success")
    rule.tx("carol", T_FROM, A("alice"), A("pair"), tok(100), expect="success")
    rule.tx("owner", "setRule(bool,address,uint256,uint256)", False, ZERO_ROLE, 0, 0, expect="success")
    rule.xfer("alice", "pair", tok(10), expect="success")
    owner_only = ["Whitelist(address,bool)", "SetTrasferOFF(bool)", "setRule(bool,address,uint256,uint256)", "transferOwnership(address)"]
    scenarios = [
        sanity(),
        scen("transfer_kill_switch", "SetTrasferOFF(false) turns transfers OFF: normal wallets (and the owner) cannot transfer/approve/transferFrom; whitelisted wallets can; transferFrom needs BOTH the caller and the sender whitelisted; increase/decreaseAllowance are not restricted; switching back ON.", ks, special=True),
        scen("setrule_inert", "setRule with restrictive values (limited, pair, max 1 token, min 1000 tokens) is stored but no transfer checks it: transfers behave as without it.", rule),
        ownership_scenario("SetTrasferOFF(bool)", [False], has_renounce=False),
        non_owner("Whitelist(address,bool)", [A("alice"), True]),
        non_owner("SetTrasferOFF(bool)", [False], after_views=["TransferON()"]),
        non_owner("setRule(bool,address,uint256,uint256)", [True, A("pair"), tok(1), tok(1000)], after_views=["limited()", "maxHoldingAmount()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["owner()"]),
    ]
    scenarios[4]["steps"].append({"id": "v02", "kind": "view", "caller": "owner", "sig": "Whitelists(address)", "args": [A("alice")]})
    write("rc08", "brix", owner_only, scenarios,
          notes="No renounceOwnership in this contract (its Ownable copy has only transferOwnership). The owner is NOT whitelisted, so it is blocked too while transfers are off; roles are funded and allowances set before the switch. uniswapV2Pair here is just a stored setRule value.")


# ---------------------------------------------------------------- rc09 SSP


def rc09():
    INIT = 10_000_000_000_000
    cap = S()
    cap.view("maxSupply()").view("totalSupply()").view("INITIAL_SUPPLY()")
    cap.tx("owner", "mintTokens(address,uint256)", A("alice"), 1000, expect="success")  # 1000 whole tokens
    cap.view(V_BAL, A("alice"), uint=tok(1000))
    cap.tx("owner", "mintTokens(address,uint256)", A("alice"), 0, expect="revert")
    cap.tx("owner", "mintTokens(address,uint256)", ZERO_ROLE, 1, expect="revert")
    cap.tx("owner", "mintTokens(address,uint256)", A("bob"), INIT - 1000, expect="success")  # exactly at cap
    cap.view("totalSupply()", uint=tok(2 * INIT))
    cap.tx("owner", "mintTokens(address,uint256)", A("bob"), 1, expect="revert")  # over cap
    cap.tx("owner", "updateMaxSupply(uint256)", 2 * INIT - 1, expect="revert")  # below current supply
    cap.tx("owner", "updateMaxSupply(uint256)", 3 * INIT, expect="success")
    cap.view("maxSupply()")
    cap.tx("owner", "mintTokens(address,uint256)", A("bob"), 1, expect="success")
    cap.tx("owner", "mintTokens(address,uint256)", A("bob"), 2**250, expect="revert")  # *10**18 overflows
    cap.tx("owner", "updateMaxSupply(uint256)", 2 * INIT + 1, expect="success")  # exactly current supply
    cap.tx("owner", "mintTokens(address,uint256)", A("bob"), 1, expect="revert")
    pause = S()
    pause.xfer("owner", "alice", tok(1000), expect="success")
    pause.tx("alice", T_APPROVE, A("bob"), tok(500), expect="success")
    pause.tx("owner", "pause()", expect="success")
    pause.view("paused()")
    pause.tx("owner", "pause()", expect="revert")
    pause.xfer("alice", "bob", tok(10), expect="revert")
    pause.xfer("owner", "alice", tok(10), expect="revert")
    pause.tx("bob", T_FROM, A("alice"), A("carol"), tok(10), expect="revert")
    pause.tx("alice", T_APPROVE, A("carol"), tok(10), expect="success")  # approve is not paused
    pause.tx("alice", "burn(uint256)", tok(1), expect="revert")
    pause.tx("owner", "mintTokens(address,uint256)", A("alice"), 1, expect="revert")
    pause.tx("owner", "unpause()", expect="success")
    pause.tx("owner", "unpause()", expect="revert")
    pause.xfer("alice", "bob", tok(10), expect="success")
    pause.tx("alice", "burn(uint256)", tok(1), expect="success")
    pause.tx("bob", T_FROM, A("alice"), A("carol"), tok(10), expect="success")
    burn = S()
    burn.xfer("owner", "alice", tok(100), expect="success")
    burn.tx("alice", "burn(uint256)", tok(101), expect="revert")
    burn.tx("alice", "burn(uint256)", tok(40), expect="success")
    burn.tx("bob", "burnFrom(address,uint256)", A("alice"), tok(1), expect="revert")
    burn.tx("alice", T_APPROVE, A("bob"), tok(20), expect="success")
    burn.tx("bob", "burnFrom(address,uint256)", A("alice"), tok(20), expect="success")
    burn.view(V_ALLOW, A("alice"), A("bob"))
    owner_only = ["mintTokens(address,uint256)", "updateMaxSupply(uint256)", "pause()", "unpause()", "renounceOwnership()", "transferOwnership(address)"]
    psetup = S().tx("owner", "pause()", expect="success")
    scenarios = [
        sanity(),
        scen("mint_cap", "mintTokens takes WHOLE tokens (x 10**18): under the cap, exactly at the cap, over the cap; updateMaxSupply (also whole tokens) cannot go below supply; raising the cap allows more minting.", cap, special=True),
        scen("pause", "pause() blocks transfer, transferFrom, burn and mint (approve still works); unpause restores them; double pause/unpause revert.", pause, special=True),
        scen("burn", "Holder burn and burnFrom with allowance.", burn),
        ownership_scenario("pause()", []),
        non_owner("mintTokens(address,uint256)", [A("alice"), 1000], after_views=["totalSupply()"]),
        non_owner("updateMaxSupply(uint256)", [10**15], after_views=["maxSupply()"]),
        non_owner("pause()", [], after_views=["paused()"]),
        non_owner("unpause()", [], setup=psetup, after_views=["paused()"]),
        non_owner("renounceOwnership()", [], after_views=["owner()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["owner()"]),
    ]
    write("rc09", "SouthSudanPoundToken", owner_only, scenarios,
          notes="mintTokens and updateMaxSupply multiply their argument by 10**18 (whole tokens). Pause applies to every balance change through _update (transfer, transferFrom, burn, burnFrom, mint).")


# ---------------------------------------------------------------- rc10 DEBOTOKEN


def rc10():
    om = S()
    om.view("totalSupply()")
    om.tx("owner", "mint(address,uint256)", A("alice"), tok(500), expect="success")
    om.view("totalSupply()", uint=tok(1_000_500))
    om.view(V_BAL, A("alice"), uint=tok(500))
    om.tx("owner", "mint(address,uint256)", A("owner"), tok(1), expect="success")
    om.tx("owner", "mint(address,uint256)", A("alice"), 0, expect="revert")
    om.tx("owner", "mint(address,uint256)", ZERO_ROLE, 1, expect="revert")
    om.tx("owner", "mint(address,uint256)", A("bob"), 2**256 - 1, expect="revert")  # totalSupply overflow
    om.xfer("alice", "bob", tok(100), expect="success")
    nm = S()
    nm.tx("alice", "mint(address,uint256)", A("alice"), tok(500), expect="revert")
    nm.view("totalSupply()")
    nm.tx("owner", "transferOwnership(address)", A("bob"), expect="success")
    nm.view("getOwner()")
    nm.tx("owner", "mint(address,uint256)", A("owner"), tok(1), expect="revert")
    nm.tx("bob", "mint(address,uint256)", A("bob"), tok(1), expect="success")
    nm.tx("bob", "renounceOwnership()", expect="success")
    nm.tx("bob", "mint(address,uint256)", A("bob"), tok(1), expect="revert")
    burn = S()
    burn.xfer("owner", "alice", tok(100), expect="success")
    burn.tx("alice", "burn(uint256)", 0, expect="revert")
    burn.tx("alice", "burn(uint256)", tok(101), expect="revert")
    burn.tx("alice", "burn(uint256)", tok(40), expect="success")
    burn.xfer("alice", "bob", 0, expect="revert")
    owner_only = ["mint(address,uint256)", "renounceOwnership()", "transferOwnership(address)"]
    scenarios = [
        sanity(),
        scen("owner_mint", "Owner mint (no cap): increases totalSupply and the balance; zero amount / zero address / overflow revert; minted tokens transfer.", om, special=True),
        non_owner("mint(address,uint256)", [A("alice"), tok(500)], after_views=["totalSupply()"]),
        scen("mint_after_ownership_change", "Non-owner mint reverts; after transferOwnership(bob) the old owner cannot mint and bob can; after renounce nobody can.", nm, special=True),
        scen("burn", "Holder burn and zero-amount guards.", burn),
        non_owner("renounceOwnership()", [], after_views=["getOwner()"]),
        non_owner("transferOwnership(address)", [A("alice")], after_views=["getOwner()"]),
    ]
    scenarios[2]["special_rule"] = True
    write("rc10", "DEBOTOKENToken", owner_only, scenarios, notes="Owner is reported by getOwner() (no owner()).")


if __name__ == "__main__":
    for fn in (rc01, rc02, rc03, rc04, rc05, rc06, rc07, rc08, rc09, rc10):
        fn()
    print("wrote", sorted(p.name for p in OUT.glob("rc*.json")))
