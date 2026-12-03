"""H69: Re-executable fixed19 Programmable 1D Elementary Cellular Automaton 6-Cell Ring VM.

Simulates any of the 256 Wolfram Elementary Cellular Automata (default: Rule 110)
on a 6-cell periodic binary ring ``C[0..5]`` with a programmable 8-bit rule table
``R[0..7]`` (ASCII ``'0'`` / ``'1'``) and ``ANS`` (``!``), compiled under
StrictAlloc with generation-tagged handles and scope leak checks.

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS``):

    (c i v) -> C[i] := v (i in '0'..'5'), emit v
    (g i _) -> emit C[i]
    (r k v) -> R[k] := v (k in '0'..'7'), emit v
    (q k _) -> emit R[k]
    (S _ _) -> synchronous CA step on C[0..5] via 3-level mux over R[0..7], emit popcount
    (P _ _) -> emit popcount '0' + sum(C[i] - '0')
    (X _ _) -> invert all 6 cells ('0' <-> '1'), emit new popcount
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ._native_eval_add import UNARY
from .cycles import PAIR_GAP, jump_cell, padding, pair_cell, pair_residue
from .native_asm import LAP, STEP, Conflict, Laps, Memory, bootstrap, once, seed as byte_seed
from .native_ir_loop import EOF_WORD, TABLE_LAPS
from .strict_alloc import RegRef, StrictAlloc, reg_addr

LOWERING = "fixed19-native-lisp-ca1d-v1"
INIT_CHAR = ord("0")
RING_SIZE = 6
RULE_BITS = 8
# Default rule: Wolfram Rule 110 = 0b01101110 -> R[k] = (110 >> k) & 1
DEFAULT_RULE = tuple(ord("0") + ((110 >> k) & 1) for k in range(RULE_BITS))
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H69 1D Elementary Cellular Automaton 6-cell ring VM."""
    cells = [initial] * RING_SIZE
    rule = list(DEFAULT_RULE)
    ans = initial
    out = bytearray()
    idx = 0
    while idx < len(stdin):
        if stdin[idx] == 0:
            break
        if idx + 7 > len(stdin):
            break
        op = stdin[idx + 1]
        r1 = stdin[idx + 3]
        r2 = stdin[idx + 5]
        v1 = ans if r1 == ord("!") else r1
        v2 = ans if r2 == ord("!") else r2
        slot = v1 - 48
        if op == ord("c"):
            if 0 <= slot < RING_SIZE:
                cells[slot] = v2
            res = v2
        elif op == ord("g"):
            res = cells[slot] if 0 <= slot < RING_SIZE else 0
        elif op == ord("r"):
            if 0 <= slot < RULE_BITS:
                rule[slot] = v2
            res = v2
        elif op == ord("q"):
            res = rule[slot] if 0 <= slot < RULE_BITS else 0
        elif op == ord("S"):
            nxt = [initial] * RING_SIZE
            for i in range(RING_SIZE):
                left = (cells[(i - 1) % RING_SIZE] - 48) & 1
                mid = (cells[i] - 48) & 1
                right = (cells[(i + 1) % RING_SIZE] - 48) & 1
                nxt[i] = rule[(left << 2) | (mid << 1) | right]
            cells = nxt
            res = 48 + sum((c - 48) & 1 for c in cells)
        elif op == ord("P"):
            res = 48 + sum((c - 48) & 1 for c in cells)
        elif op == ord("X"):
            cells = [ord("1") if c == ord("0") else ord("0") for c in cells]
            res = 48 + sum((c - 48) & 1 for c in cells)
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispCa1dRepl:
    image: bytes
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)


def build_lisp_ca1d(rounds: int = 3, params: dict[str, int] | None = None) -> LispCa1dRepl:
    p = PARAMS if params is None else params
    memory = Memory()
    y, w, u, v, c2, m80 = p["Y"], p["W"], p["U"], p["V"], p["C2"], p["M80"]
    for name, s in (("Y", 0), ("W", 0), ("V", 0), ("U", 2), ("C2", 0), ("M80", 0)):
        memory.claim(p[name], s, name)

    far = p["far"]
    landing = far + p["budget"]
    landing += -landing % STEP
    base = (landing - pair_residue("input")) // LAP * LAP + LAP
    laps = Laps(memory, base)
    pairs = laps.pairs
    pair, move, crazy = laps.pair, laps.move, laps.crazy
    position = laps.position
    constants: list[tuple[int, int]] = []

    def put(name: str, after: int) -> int:
        at = position(laps.lap, name)
        while at <= after:
            laps.lap += 1
            at = position(laps.lap, name)
        return pair(name)

    def move_any(pointer: int) -> int:
        lap = laps.lap
        while True:
            at = position(lap, "move")
            if laps.off is None or memory.fits(laps.off + at, pointer):
                break
            lap += 1
            if lap > laps.lap + 300:
                raise Conflict(f"no room for pointer {pointer}")
        pair("move", lap)
        laps.off = pointer - at
        laps.lap = lap
        return at

    def access_any(cell: RegRef) -> None:
        addr = reg_addr(cell)
        move_any(addr - 22)
        crazy(addr)

    def rotate_reg(cell: RegRef) -> None:
        addr = reg_addr(cell)
        move_any(addr - 93)
        laps.lap += 1
        pair("rotate", laps.lap)

    def zero_and_access(target_cell: RegRef) -> None:
        target_addr = reg_addr(target_cell)
        rot_lap = laps.lap
        while True:
            z = laps.off + position(rot_lap, "rotate")
            if (memory.free(z) or memory.cells.get(z) == (0, "zero")) and memory.fits(z + 1, target_addr - 22):
                break
            rot_lap += 1
            if rot_lap > laps.lap + 300:
                raise Conflict("no room for zero cell")
        memory.cells[z] = (0, "zero")
        pair("rotate", rot_lap)
        laps.lap = rot_lap
        at = position(rot_lap, "move")
        pair("move", rot_lap)
        laps.off = (target_addr - 22) - at
        crazy(target_addr)

    pair("input", 0)
    first_move = move(y - 22)
    jb_d = p["P"] + 22 + PAIR_GAP + 1 + p["slack"]
    for lag in (0, PAIR_GAP):
        constants.append((jb_d - lag, landing))
    entry = jb_d - landing + first_move
    for lag in (-PAIR_GAP, PAIR_GAP):
        memory.claim(entry + lag, y - 22)

    crazy(y)
    access_any(w)
    move(w - LAP, exact=True)
    laps.lap += 1
    dispatch = pair("move", laps.lap)
    laps.lap += TABLE_LAPS
    table_move = pair("move", laps.lap)
    table = table_move - dispatch
    for byte in range(1, 256):
        memory.claim(table + byte, p["table"])
    memory.claim(table, p["eof"])
    memory.claim(table + EOF_WORD, p["eof"])
    jump_a = table_move + PAIR_GAP + 1
    resume = jump_a + 1 + (-(jump_a + 1) % STEP)
    for lag in (0, PAIR_GAP):
        constants.append((p["table"] + 5 - lag, resume))
        memory.claim(p["eof"] + 5 - lag, p["halt"])
    halt_at = p["halt"] + 1
    memory.claim(halt_at, once("halt", halt_at), "halt")
    for address, value in constants:
        memory.claim(address, byte_seed(value)[0], "seed")

    reserved = {entry - PAIR_GAP, entry, entry + PAIR_GAP, *range(p["eof"] + 1, halt_at + 1)}

    def claim_const(val: int, name: str) -> int:
        for addr in range(46, 124):
            if memory.free(addr) and addr not in reserved:
                memory.claim(addr, val, name)
                return addr
        raise Conflict(f"no room for constant {name}")

    k1 = claim_const(1, "k1")     # also -80 mod 81 ('P')
    k26 = claim_const(26, "k26")  # -55 mod 81 ('7')
    k27 = claim_const(27, "k27")  # -54 mod 81 ('6')
    k28 = claim_const(28, "k28")  # -53 mod 81 ('5')
    k29 = claim_const(29, "k29")  # -52 mod 81 ('4')
    k30 = claim_const(30, "k30")  # -51 mod 81 ('3')
    k31 = claim_const(31, "k31")  # -50 mod 81 ('2')
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k48 = claim_const(48, "k48")  # +'0', -33 ('!'), -114 ('r')
    k49 = claim_const(49, "k49")  # +'1', -113 ('q')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k63 = claim_const(63, "k63")  # -99 mod 81 ('c')
    k74 = claim_const(74, "k74")  # -88 mod 81 ('X')
    k79 = claim_const(79, "k79")  # -83 mod 81 ('S')
    k_idx = (k33, k32, k31, k30, k29, k28, k27, k26)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    cell_regs = [reg_pool.pop(0) for _ in range(RING_SIZE)]
    rule_regs = [reg_pool.pop(0) for _ in range(RULE_BITS)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(RING_SIZE):
        memory.claim(cell_regs[i], INIT_CHAR, f"cell_{i}")
    for k in range(RULE_BITS):
        memory.claim(rule_regs[k], DEFAULT_RULE[k], f"rule_{k}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*cell_regs, *rule_regs, ans_reg):
        sa.mark_live(perm_r, owner="permanent")

    laps.off = p["table"] + 5 - resume
    laps.lap = (resume - base) // LAP
    if position(laps.lap, "output") <= resume:
        laps.lap += 1
    access_any(w)
    access_any(y)
    access_any(y)
    zero_and_access(y)
    access_any(u)
    access_any(v)
    access_any(w)

    def alloc() -> RegRef:
        return sa.alloc_handle(site="alloc")

    def drop(r: RegRef) -> None:
        sa.drop(r, site="drop")

    def ctrl(k: int, r: RegRef) -> None:
        if k == 0:
            zero_and_access(r)
        elif k == 1:
            zero_and_access(y)
            access_any(r)
        elif k == 2:
            zero_and_access(c2)
            access_any(r)

    def reset(r: RegRef, k: int = 1) -> None:
        ctrl(1, r)
        ctrl(2, r)
        ctrl(0, r)
        if k == 0:
            ctrl(1, r)
        elif k == 2:
            ctrl(2, r)

    def load(r: RegRef) -> None:
        ctrl(2, r)
        ctrl(2, r)

    def mask_low4(r: RegRef) -> RegRef:
        zero_and_access(m80)
        access_any(r)
        zero_and_access(m80)
        access_any(r)
        return r

    def copy(src: RegRef, dst: RegRef | None = None) -> RegRef:
        dst_h = sa.copy(src, dst=dst, site="copy")
        reset(tmp_copy, 1)
        reset(dst_h, 1)
        load(src)
        access_any(tmp_copy)
        access_any(dst_h)
        return dst_h

    def uniform(k: int) -> RegRef:
        r = alloc()
        reset(r, k)
        return r

    def unary_ip(r: RegRef, tbl: tuple[int, int, int]) -> RegRef:
        for kind, k in UNARY[tbl]:
            if kind == "ctrl":
                ctrl(k, r)
            else:
                dst = uniform(k)
                load(r)
                access_any(dst)
                drop(r)
                r = dst
        return r

    def un(src: RegRef, tbl: tuple[int, int, int]) -> RegRef:
        return unary_ip(copy(src), tbl)

    def cz_consume(a_reg: RegRef, b_r: RegRef) -> RegRef:
        load(a_reg)
        access_any(b_r)
        drop(a_reg)
        return b_r

    def shl(r: RegRef) -> RegRef:
        for _ in range(17):
            rotate_reg(r)
        return r

    def s_full(x: RegRef, y_r: RegRef) -> RegRef:
        left = cz_consume(copy(x), un(y_r, (0, 2, 1)))
        left = unary_ip(left, (2, 1, 0))
        right = cz_consume(un(x, (0, 2, 1)), un(y_r, (2, 2, 0)))
        right = unary_ip(right, (0, 2, 1))
        return cz_consume(left, right)

    def g_full(x: RegRef, y_r: RegRef) -> RegRef:
        g = cz_consume(un(x, (0, 2, 1)), un(y_r, (2, 1, 0)))
        return unary_ip(g, (1, 0, 0))

    def s_01(s: RegRef, c: RegRef) -> RegRef:
        left = cz_consume(copy(s), un(c, (0, 2, 1)))
        right = cz_consume(copy(s), un(s, (0, 2, 0)))
        return unary_ip(cz_consume(left, right), (0, 2, 1))

    def g_01(s: RegRef, c: RegRef) -> RegRef:
        return unary_ip(cz_consume(copy(s), copy(c)), (0, 0, 1))

    def keep(v_r: RegRef, m_r: RegRef) -> RegRef:
        left = cz_consume(copy(v_r), un(v_r, (0, 2, 1)))
        right = cz_consume(un(v_r, (1, 1, 2)), un(m_r, (0, 2, 1)))
        right = unary_ip(right, (0, 2, 1))
        return unary_ip(cz_consume(left, right), (0, 2, 1))

    def oradd(x: RegRef, y_r: RegRef) -> RegRef:
        return unary_ip(cz_consume(un(x, (2, 1, 0)), un(y_r, (1, 0, 2))), (1, 2, 0))

    def add_in_loop(x: RegRef, y_r: RegRef, rnds: int) -> RegRef:
        s = s_full(x, y_r)
        c = shl(g_full(x, y_r))
        for _ in range(rnds):
            s2 = s_01(s, c)
            c2_r = shl(g_01(s, c))
            drop(s)
            drop(c)
            s, c = s2, c2_r
        drop(c)
        return s

    def read_into(skip_before: int = 0) -> RegRef:
        dst = alloc()
        reset(tmp_copy, 1)
        reset(dst, 1)
        after = position(laps.lap - 1, "crazy")
        for _ in range(skip_before + 1):
            after = put("input", after)
        access_any(tmp_copy)
        access_any(dst)
        return dst

    def broadcast_t0(r: RegRef) -> RegRef:
        b0 = keep(r, k1)
        b0_s1 = shl(copy(b0))
        b01 = oradd(b0, b0_s1)
        drop(b0)
        drop(b0_s1)
        b23 = shl(shl(copy(b01)))
        out_r = mask_low4(oradd(b01, b23))
        drop(b01)
        drop(b23)
        return out_r

    def is_zero4(r: RegRef) -> RegRef:
        nz = mask_low4(un(r, (0, 1, 1)))
        nz_r1 = copy(nz)
        rotate_reg(nz_r1)
        d01 = oradd(nz, nz_r1)
        drop(nz)
        drop(nz_r1)
        d01_r2 = copy(d01)
        rotate_reg(d01_r2)
        rotate_reg(d01_r2)
        any_nz = oradd(d01, d01_r2)
        drop(d01)
        drop(d01_r2)
        nz0 = keep(any_nz, k1)
        drop(any_nz)
        eq0 = unary_ip(nz0, (1, 0, 0))
        out_r = broadcast_t0(eq0)
        drop(eq0)
        return out_r

    def eq_const(r: RegRef, k_neg: int) -> RegRef:
        d = mask_low4(add_in_loop(r, k_neg, rounds))
        m = is_zero4(d)
        drop(d)
        return m

    def resolve_tok(tok: RegRef) -> RegRef:
        m_bang = eq_const(tok, k48)
        m_not = mask_low4(un(m_bang, (1, 0, 0)))
        kb = keep(ans_reg, m_bang)
        kd = keep(tok, m_not)
        drop(m_bang)
        drop(m_not)
        val = oradd(kb, kd)
        drop(kb)
        drop(kd)
        return val

    def mux_select(mask: RegRef, a_if_1: RegRef, b_if_0: RegRef) -> RegRef:
        not_m = mask_low4(un(mask, (1, 0, 0)))
        pa = keep(a_if_1, mask)
        pb = keep(b_if_0, not_m)
        drop(not_m)
        out = oradd(pa, pb)
        drop(pa)
        drop(pb)
        return out

    def mux_update(reg: RegRef, new_val: RegRef, wr_mask: RegRef) -> None:
        updated = mux_select(wr_mask, new_val, reg)
        copy(updated, reg)
        drop(updated)

    def ca_next_cell(left_r: RegRef, mid_r: RegRef, right_r: RegRef) -> RegRef:
        """3-level binary mux over R[0..7] using t0 of '0'/'1' cells directly."""
        m_r = broadcast_t0(right_r)
        t0 = mux_select(m_r, rule_regs[1], rule_regs[0])
        t1 = mux_select(m_r, rule_regs[3], rule_regs[2])
        t2 = mux_select(m_r, rule_regs[5], rule_regs[4])
        t3 = mux_select(m_r, rule_regs[7], rule_regs[6])
        drop(m_r)

        m_m = broadcast_t0(mid_r)
        u0 = mux_select(m_m, t1, t0)
        u1 = mux_select(m_m, t3, t2)
        drop(m_m)
        drop(t0)
        drop(t1)
        drop(t2)
        drop(t3)

        m_l = broadcast_t0(left_r)
        res_c = mux_select(m_l, u1, u0)
        drop(m_l)
        drop(u0)
        drop(u1)
        return res_c

    op_reg = read_into(skip_before=0)
    r1_reg = read_into(skip_before=1)
    r2_reg = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)

    v1 = resolve_tok(r1_reg)
    drop(r1_reg)
    v2 = resolve_tok(r2_reg)
    drop(r2_reg)

    with sa.scope("ca1d_eval") as sc_eval:
        # 1. (c i v) write cell C[i]
        m_set_c = eq_const(op_reg, k63)  # 'c'
        for i in range(RING_SIZE):
            m_slot = eq_const(v1, k_idx[i])
            wr = keep(m_set_c, m_slot)
            drop(m_slot)
            mux_update(cell_regs[i], v2, wr)
            drop(wr)

        # 2. (r k v) write rule bit R[k]
        m_set_r = eq_const(op_reg, k48)  # 'r'
        for k in range(RULE_BITS):
            m_slot = eq_const(v1, k_idx[k])
            wr = keep(m_set_r, m_slot)
            drop(m_slot)
            mux_update(rule_regs[k], v2, wr)
            drop(wr)

        # 3. (S _ _) synchronous CA step on 6-cell periodic ring
        m_step = eq_const(op_reg, k79)  # 'S'
        nxt_cells = [
            ca_next_cell(cell_regs[(i - 1) % RING_SIZE], cell_regs[i], cell_regs[(i + 1) % RING_SIZE])
            for i in range(RING_SIZE)
        ]
        for cr, nr in zip(cell_regs, nxt_cells):
            mux_update(cr, nr, m_step)
            drop(nr)

        # 4. (X _ _) invert all 6 cells ('0' <-> '1')
        m_inv = eq_const(op_reg, k74)  # 'X'
        for cr in cell_regs:
            m_is1 = broadcast_t0(cr)
            flipped = mux_select(m_is1, k48, k49)
            drop(m_is1)
            mux_update(cr, flipped, m_inv)
            drop(flipped)

        # 5. Popcount '0' + sum(C[i] - '0')
        pop_acc = copy(k48)
        for cr in cell_regs:
            bit_i = keep(cr, k1)
            nxt_p = mask_low4(add_in_loop(pop_acc, bit_i, rounds))
            drop(bit_i)
            drop(pop_acc)
            pop_acc = nxt_p

        # 6. (g i _) read cell and (q k _) read rule bit
        get_c = uniform(0)
        for i in range(RING_SIZE):
            m_slot = eq_const(v1, k_idx[i])
            part = keep(cell_regs[i], m_slot)
            drop(m_slot)
            nxt = oradd(get_c, part)
            drop(get_c)
            drop(part)
            get_c = nxt

        get_r = uniform(0)
        for k in range(RULE_BITS):
            m_slot = eq_const(v1, k_idx[k])
            part = keep(rule_regs[k], m_slot)
            drop(m_slot)
            nxt = oradd(get_r, part)
            drop(get_r)
            drop(part)
            get_r = nxt

        # Combine output
        m_get_c = eq_const(op_reg, k59)  # 'g'
        m_get_r = eq_const(op_reg, k49)  # 'q'
        m_pop = eq_const(op_reg, k1)     # 'P'

        m_set_any = oradd(m_set_c, m_set_r)
        drop(m_set_c)
        drop(m_set_r)
        m_sx = oradd(m_step, m_inv)
        drop(m_step)
        drop(m_inv)
        m_pop_any = oradd(m_sx, m_pop)
        drop(m_sx)
        drop(m_pop)

        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        res = keep(v2, m_set_any)
        drop(m_set_any)
        res = acc_term(res, get_c, m_get_c)
        drop(get_c)
        drop(m_get_c)
        res = acc_term(res, get_r, m_get_r)
        drop(get_r)
        drop(m_get_r)
        res = acc_term(res, pop_acc, m_pop_any)
        drop(pop_acc)
        drop(m_pop_any)
        sc_eval.keep(res)

    drop(op_reg)
    drop(v1)
    drop(v2)

    copy(res, ans_reg)
    load(res)
    drop(res)
    last = position(laps.lap - 1, "crazy")
    put("output", last)

    back = move_any(p["P"])
    jump_b = back + 22 + PAIR_GAP + 1 + p["slack"]

    def scratch(s: int) -> int:
        for address in range(33, 127):
            if all(memory.free(address + i) for i in range(4)):
                memory.claim(address, s, "scratch")
                return address
        raise Conflict("no room for a prologue cell")

    code = bootstrap(memory, far=far)
    for address, value in constants:
        code.at(address, "rotate", byte_seed(value)[1])
    s1, c125, c121, temp, zero_p, s26, s80 = (scratch(s) for s in (26, 125, 121, 0, 0, 26, 80))
    code.at(u, "rotate", 12)
    code.at(s1, "rotate", 16)
    code.at(c125, "crazy")
    code.at(c121, "crazy")
    code.at(temp, "crazy")
    code.at(u, "crazy")
    code.at(zero_p, "rotate")
    code.at(c125, "crazy")
    code.at(u, "crazy")
    code.at(v, "crazy")
    code.at(w, "crazy")
    code.at(zero_p, "rotate")
    code.at(y, "crazy")
    code.at(zero_p, "rotate")
    code.at(c2, "crazy")
    for _ in range(6):
        code.at(s26, "rotate", 15)
        code.at(c2, "crazy")
    code.at(zero_p, "rotate")
    code.at(m80, "crazy")
    code.at(s80, "rotate", 18)
    code.at(m80, "crazy")

    for _ in range(2500):
        pointer = entry - PAIR_GAP - (first_move - code.c)
        if code.c >= landing:
            raise Conflict("prologue is longer than its budget")
        if 0 <= pointer < 128 and memory.fits(code.d, pointer):
            code.emit("move")
            break
        code.nop()
    else:
        raise Conflict("no entry pointer")

    end = jump_b
    cells: list[int | None] = [None] * (end + 1)
    for address, (value, _) in memory.cells.items():
        if address > end:
            raise Conflict("data beyond the code")
        cells[address] = value
    for name, at in pairs:
        for offset, first in ((0, True), (PAIR_GAP, False)):
            if cells[at + offset] is not None:
                raise Conflict("loop cells overlap")
            cells[at + offset] = pair_cell(name, at + offset, first)
    for at in (jump_a, jump_b):
        if cells[at] is not None:
            raise Conflict("jump overlaps")
        cells[at] = jump_cell(at)
    image = bytes((_PAD[i % 94] if i >= far else 0) if value is None else value for i, value in enumerate(cells))
    return LispCa1dRepl(
        image,
        {"ANS": ans_reg, "C0": cell_regs[0], "R0": rule_regs[0], "C2": c2, "M80": m80, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
