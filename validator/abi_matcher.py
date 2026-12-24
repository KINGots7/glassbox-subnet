"""Selector extraction and ABI F1 scoring (10% weight)."""

from __future__ import annotations

import json
from Crypto.Hash import keccak


def keccak256(data: bytes) -> bytes:
    h = keccak.new(digest_bits=256)
    h.update(data)
    return h.digest()


def function_signature(entry: dict) -> str:
    inputs = ",".join(inp.get("type", "") for inp in entry.get("inputs", []))
    return f"{entry['name']}({inputs})"


def selector_for_signature(signature: str) -> str:
    return "0x" + keccak256(signature.encode("utf-8")).hex()[:8]


def selectors_from_abi(abi: list[dict]) -> dict[str, str]:
    """Map 4-byte selector -> canonical signature for external functions."""
    selectors: dict[str, str] = {}
    for entry in abi or []:
        if entry.get("type") != "function":
            continue
        sig = function_signature(entry)
        selectors[selector_for_signature(sig)] = sig
    return selectors


def _decode_hex(bytecode_hex: str) -> bytes | None:
    try:
        return bytes.fromhex(bytecode_hex[2:] if bytecode_hex.startswith("0x") else bytecode_hex)
    except ValueError:
        return None


def _instructions(code: bytes) -> list[tuple[int, int, bytes]]:
    """Linear, push-operand-aware instruction walk: (offset, opcode, operand)."""
    out: list[tuple[int, int, bytes]] = []
    i = 0
    while i < len(code):
        op = code[i]
        size = op - 0x5F if 0x60 <= op <= 0x7F else 0
        out.append((i, op, code[i + 1 : i + 1 + size]))
        i += 1 + size
    return out


def _is_dup_or_swap(op: int) -> bool:
    return 0x80 <= op <= 0x9F


def _legacy_push4_scan(code: bytes) -> set[str]:
    """The v0.6.3 scan: every 0x63 byte read as PUSH4 (kept verbatim)."""
    found: set[str] = set()
    i = 0
    while i < len(code):
        op = code[i]
        if op == 0x63 and i + 4 < len(code):
            found.add("0x" + code[i + 1 : i + 5].hex())
            i += 5
        else:
            i += 1
    return found


def selectors_from_bytecode(bytecode_hex: str) -> set[str]:
    """Best-effort extraction of selectors referenced in a dispatcher.

    Secondary signal only (miner prompt hints); ABI selectors are
    authoritative for F1 and grading never uses this function.

    The result is the union of:

    * the v0.6.3 byte scan (every ``0x63`` byte read as PUSH4 + 4 bytes), kept
      unchanged so earlier outputs are a subset of the new ones;
    * an instruction-aligned walk collecting every PUSH4 operand (the byte
      scan can skip a real PUSH4 when a ``0x63`` byte inside earlier push data
      swallows it);
    * dispatcher comparisons of selectors with leading zero bytes, which both
      the legacy and the via-IR optimiser push with a shorter PUSH1..PUSH3
      (legacy: ``DUP1 PUSH3 x EQ``, via-IR: ``SWAP1 DUP2 PUSH3 x EQ``; also
      ``GT``/``LT`` binary-search splits) followed by ``PUSHn tag JUMPI``.
      Accepted only when the code extracts a selector (``PUSH1 0xe0 SHR``).
    """
    code = _decode_hex(bytecode_hex)
    if code is None:
        return set()
    found = _legacy_push4_scan(code)
    instrs = _instructions(code)
    has_dispatcher = any(
        op == 0x60 and arg == b"\xe0" and k + 1 < len(instrs) and instrs[k + 1][1] == 0x1C
        for k, (_, op, arg) in enumerate(instrs)
    )
    for k, (_, op, arg) in enumerate(instrs):
        if op == 0x63 and len(arg) == 4:
            found.add("0x" + arg.hex())
            continue
        if not has_dispatcher or not (0x60 <= op <= 0x62) or len(arg) != op - 0x5F:
            continue
        # PUSH1..PUSH3 <short selector> (EQ | GT | LT) PUSHn <tag> JUMPI,
        # with the selector copy produced by a DUP right before the push.
        if k == 0 or not _is_dup_or_swap(instrs[k - 1][1]):
            continue
        if k + 3 >= len(instrs):
            continue
        cmp_op = instrs[k + 1][1]
        if cmp_op not in (0x14, 0x10, 0x11):  # EQ, LT, GT
            continue
        if not (0x60 <= instrs[k + 2][1] <= 0x7F) or instrs[k + 3][1] != 0x57:
            continue
        value = int.from_bytes(arg, "big")
        # Selectors with one leading zero byte use PUSH3; shorter ones are
        # vanishingly rare and much more likely to be ordinary constants.
        if value < 0x010000:
            continue
        found.add("0x" + value.to_bytes(4, "big").hex())
    return found


# Both the legacy and the via-IR pipeline start contract code with
# ``PUSH1 0x80 PUSH1 0x40`` (free memory pointer setup; legacy follows with
# MSTORE, via-IR may DUP first). Inside creation code the embedded runtime
# follows the constructor's terminating INVALID/RETURN/STOP byte.
_CODE_PROLOGUE = bytes.fromhex("60806040")
_SEGMENT_BOUNDARY_PREV = (0xFE, 0xF3, 0x00)


def _code_segments(code: bytes) -> list[tuple[int, bytes]]:
    """Split creation code into (start, bytes) segments at each code prologue.

    Creation code is constructor code followed by the embedded runtime (and
    data / metadata); a linear walk can lose instruction alignment at the
    boundary, and runtime jump targets / CODECOPY offsets are relative to the
    runtime's own start. Plain runtime bytecode is a single segment.
    """
    starts = [0]
    pos = code.find(_CODE_PROLOGUE, 1)
    while pos != -1:
        if code[pos - 1] in _SEGMENT_BOUNDARY_PREV:
            starts.append(pos)
        pos = code.find(_CODE_PROLOGUE, pos + 1)
    bounds = starts + [len(code)]
    return [(bounds[i], code[bounds[i] : bounds[i + 1]]) for i in range(len(starts))]


_TERMINATORS = {0x00, 0xF3, 0xFD, 0xFE, 0xFF}  # STOP RETURN REVERT INVALID SELFDESTRUCT
# External calls / contract creation end an emit path.
_PATH_STOPPERS = {0xF0, 0xF1, 0xF2, 0xF4, 0xF5, 0xFA}
_STORAGE_SLOT_HASHES: frozenset[str] | None = None


def _storage_slot_hashes() -> frozenset[str]:
    """keccak256(uint256(slot)) for small slots: precomputed data locations of
    dynamic arrays / strings that the via-IR optimiser pushes as PUSH32."""
    global _STORAGE_SLOT_HASHES
    if _STORAGE_SLOT_HASHES is None:
        _STORAGE_SLOT_HASHES = frozenset(
            "0x" + keccak256(i.to_bytes(32, "big")).hex() for i in range(256)
        )
    return _STORAGE_SLOT_HASHES


def _codecopy_constants(
    code: bytes, instrs: list[tuple[int, int, bytes]], base: int = 0
) -> list[tuple[int, bytes]]:
    """32-byte constants loaded from the code's data area via CODECOPY.

    The legacy optimiser (runs=200) moves a 32-byte constant used several
    times (e.g. the ``Transfer`` topic0 in runtime code) into a data area
    after the code and loads it with ``PUSH1 0x20 PUSHn <offset> <dst> CODECOPY``
    where ``<dst>`` is a PUSH or a DUP of the free memory pointer. Returns (instruction index of the CODECOPY, constant).
    """
    found: list[tuple[int, bytes]] = []
    for k, (_, op, _arg) in enumerate(instrs):
        if op != 0x39 or k < 3:
            continue
        size_i, off_i, dst_i = instrs[k - 3], instrs[k - 2], instrs[k - 1]
        if not all(0x60 <= x[1] <= 0x7F for x in (size_i, off_i)):
            continue
        if not (0x5F <= dst_i[1] <= 0x8F):  # PUSH0..PUSH32 or DUP1..DUP16 destination
            continue
        if int.from_bytes(size_i[2], "big") != 32:
            continue
        offset = base + int.from_bytes(off_i[2], "big")
        if offset + 32 <= len(code):
            found.append((k, code[offset : offset + 32]))
    return found


def _reaches_log(
    instrs: list[tuple[int, int, bytes]],
    start: int,
    index_of: dict[int, int],
    budget: int = 256,
) -> bool:
    """Whether code after ``instrs[start]`` reaches a LOG opcode.

    Used for topic0 values pushed before a jump to a shared emit block or an
    ABI-encoding helper (which can sit far from the LOG in the byte layout and
    contain loops). Explores fall-through, immediate ``PUSHn tag JUMP``
    targets, both ``JUMPI`` branches and — for a dynamic ``JUMP`` (internal
    function return) — return addresses pushed earlier on the same path,
    breadth-first within ``budget`` instructions. Terminators and external
    calls end a path. (via-IR may push a topic0 before the storage write that
    precedes the emit, so storage opcodes do not end a path; precomputed
    storage-slot hashes are excluded by the caller instead.)
    """
    from collections import deque

    def _jumpdest(value: bytes) -> int | None:
        target = index_of.get(int.from_bytes(value, "big"))
        if target is None or instrs[target][1] != 0x5B:
            return None
        return target

    def _immediate_target(k: int) -> int | None:
        prev = instrs[k - 1] if k > 0 else None
        if prev is None or not (0x60 <= prev[1] <= 0x7F):
            return None
        return _jumpdest(prev[2])

    queue: deque[tuple[int, tuple[int, ...]]] = deque([(start + 1, ())])
    visited: set[int] = set()
    steps = 0
    while queue and steps < budget:
        k, pending = queue.popleft()
        while k < len(instrs) and steps < budget:
            if k in visited:
                break
            visited.add(k)
            steps += 1
            op = instrs[k][1]
            if 0xA0 <= op <= 0xA4:
                return True
            if op in _TERMINATORS or op in _PATH_STOPPERS:
                break
            if op in (0x56, 0x57):
                target = _immediate_target(k)
                if op == 0x56:  # JUMP
                    if target is not None:
                        queue.append((target, pending))
                    else:
                        # Dynamic jump: return into a pushed return address.
                        queue.extend((ret, pending) for ret in pending)
                    break
                if target is not None:  # JUMPI: both branches
                    queue.append((target, pending))
            elif 0x60 <= op <= 0x62 and k + 1 < len(instrs) and instrs[k + 1][1] not in (0x56, 0x57):
                ret = _jumpdest(instrs[k][2])
                if ret is not None:
                    pending = pending + (ret,)
            k += 1
    return False


def topics_from_bytecode(bytecode_hex: str, window: int = 128) -> set[str]:
    """Best-effort extraction of 32-byte event topic0 hashes from bytecode.

    Walks EVM instructions (skipping push operands) and collects PUSH32
    values that appear within ``window`` bytes before a LOG0..LOG4 opcode —
    compilers push the event signature hash (and indexed topics) immediately
    before emitting the log. Purely a public-bytecode hint: no private task
    data is involved.

    v0.7.0 adds (as a superset of the v0.6.3 window result) 32-byte values,
    pushed or CODECOPY-loaded, from which straight-line code — following
    immediate jumps into a shared emit block — reaches a LOG opcode. This
    covers legacy and via-IR layouts where the emit helper is far away from
    the push site and legacy constants moved into the code's data area.
    """
    code = _decode_hex(bytecode_hex)
    if code is None:
        return set()
    push32: list[tuple[int, bytes]] = []
    log_positions: list[int] = []
    i = 0
    while i < len(code):
        op = code[i]
        if 0x60 <= op <= 0x7F:  # PUSH1..PUSH32
            size = op - 0x5F
            operand = code[i + 1 : i + 1 + size]
            if op == 0x7F and len(operand) == 32:
                push32.append((i + 1, operand))
            i += 1 + size
            continue
        if 0xA0 <= op <= 0xA4:  # LOG0..LOG4
            log_positions.append(i)
        i += 1
    topics: set[str] = set()
    for log_pos in log_positions:
        for pos, value in push32:
            if log_pos - window <= pos <= log_pos:
                topics.add("0x" + value.hex())
    if not log_positions:
        return topics

    for base, segment in _code_segments(code):
        instrs = [(base + off, op, arg) for off, op, arg in _instructions(segment)]
        index_of = {off - base: k for k, (off, _op, _arg) in enumerate(instrs)}
        candidates: list[tuple[int, bytes]] = [
            (k, arg) for k, (_off, op, arg) in enumerate(instrs) if op == 0x7F and len(arg) == 32
        ]
        candidates.extend(_codecopy_constants(code, instrs, base))
        for k, value in candidates:
            hex_value = "0x" + value.hex()
            if hex_value in topics:
                continue
            # A keccak topic is never mostly zero / 0xff padding (masks,
            # shifted error selectors, left-aligned string chunks).
            if sum(1 for b in value if b in (0x00, 0xFF)) > 8:
                continue
            if hex_value in _storage_slot_hashes():
                continue
            if _reaches_log(instrs, k, index_of):
                topics.add(hex_value)
    return topics


def f1_score(
    original_selectors: dict[str, str],
    candidate_selectors: dict[str, str],
    selector_map: dict[str, str] | None = None,
) -> dict:
    """Set F1 over 4-byte external function selectors.

    ``selector_map`` (original selector -> candidate selector) carries the
    validated ``@glassbox-fn`` annotation map, making the score
    naming-independent: a mapped original selector counts as matched, and a
    mapped candidate selector (for example a renamed public state-variable
    getter) is not an "extra" selector. Only pairs whose selectors exist on
    both sides count; without a map the score is the plain selector F1 as
    before.
    """
    orig = set(original_selectors)
    cand = set(candidate_selectors)
    pairs: dict[str, str] = {}
    for o, c in (selector_map or {}).items():
        o = str(o).lower()
        c = str(c).lower()
        if o in orig and c in cand and c not in pairs.values():
            pairs[o] = c
    matched = {o for o in orig if o in cand or o in pairs}
    mapped_cand = {c for o, c in pairs.items() if c not in orig}
    tp = len(matched)
    # Candidate selectors that neither name-match nor are mapped targets are
    # false positives for precision.
    tp_cand = len(cand & orig) + len(mapped_cand & cand)
    precision = tp_cand / len(cand) if cand else 0.0
    recall = tp / len(orig) if orig else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    extra = cand - orig - set(pairs.values())
    return {
        "f1": round(f1, 6),
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "matched": sorted(matched),
        "missing": sorted(orig - matched),
        "extra": sorted(extra),
        "mapped": sorted(pairs.items()),
    }


def load_abi_from_artifact(path: str) -> list[dict]:
    return json.loads(open(path, encoding="utf-8").read())
