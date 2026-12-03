"""H64: Re-executable fixed19 4-slot mutable vector & in-guest sorting network Mini-Lisp VM.

Supports 7-byte frames ``(op a b)`` operating on a 4-element mutable vector
``vec[0..3]`` (single ASCII digits ``'0'..'9'``, initialized to ``'0'``) plus
``ANS`` (``!``), compiled under StrictAlloc with generation-tagged handles
and scope leak checks:

    (v i x) -> vec[i] := x (i in '0'..'3'), emit x
    (g i _) -> emit vec[i]
    (O _ _) -> 5-comparator optimal sorting network on vec[0..3] in-place, emit vec[0]
    (R _ _) -> reverse vec[0..3] in-place, emit vec[0]
    (S _ _) -> emit '0' + sum(vec[i] - '0') mod 81
    (M _ _) -> emit max(vec[0..3])
    (m _ _) -> emit min(vec[0..3])
    (+ a b) -> digit add
    (- a b) -> digit subtract
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ._native_eval_add import UNARY
from .cycles import PAIR_GAP, jump_cell, padding, pair_cell, pair_residue
from .native_asm import LAP, STEP, Conflict, Laps, Memory, bootstrap, once, seed as byte_seed
from .native_ir_loop import EOF_WORD, TABLE_LAPS
from .strict_alloc import RegRef, StrictAlloc, reg_addr

LOWERING = "fixed19-native-lisp-vec4-v1"
INIT_CHAR = ord("0")
VEC_SLOTS = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H64 4-slot mutable vector & sorting network VM."""
    vec = [initial] * VEC_SLOTS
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
        if op == ord("v"):
            if 0 <= slot < VEC_SLOTS:
                vec[slot] = v2
            res = v2
        elif op == ord("g"):
            res = vec[slot] if 0 <= slot < VEC_SLOTS else 0
        elif op == ord("O"):
            vec.sort()
            res = vec[0]
        elif op == ord("R"):
            vec.reverse()
            res = vec[0]
        elif op == ord("S"):
            res = (48 + sum((x - 48) % 81 for x in vec)) % 81
        elif op == ord("M"):
            res = max(vec)
        elif op == ord("m"):
            res = min(vec)
        elif op == ord("+"):
            res = (v1 + (v2 - 48)) % 81
        elif op == ord("-"):
            res = (v1 - (v2 - 48)) % 81
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispVec4Repl:
    image: bytes
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)


def build_lisp_vec4(rounds: int = 3, params: dict[str, int] | None = None) -> LispVec4Repl:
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

    k1 = claim_const(1, "k1")
    k2 = claim_const(2, "k2")     # -79 mod 81 ('O')
    k4 = claim_const(4, "k4")     # -77 mod 81 ('M')
    k27 = claim_const(27, "k27")
    k30 = claim_const(30, "k30")  # -51 mod 81 ('3')
    k31 = claim_const(31, "k31")  # -50 mod 81 ('2')
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k36 = claim_const(36, "k36")  # -45 mod 81 ('-')
    k38 = claim_const(38, "k38")  # -43 mod 81 ('+')
    k44 = claim_const(44, "k44")  # -118 mod 81 ('v')
    k48 = claim_const(48, "k48")  # -33 mod 81 ('!'), +'0'
    k49 = claim_const(49, "k49")
    k53 = claim_const(53, "k53")  # -109 mod 81 ('m')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k79 = claim_const(79, "k79")  # -83 mod 81 ('S')
    k80 = claim_const(80, "k80")  # -82 mod 81 ('R')
    k_idx = (k33, k32, k31, k30)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    vec_regs = [reg_pool.pop(0) for _ in range(VEC_SLOTS)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(VEC_SLOTS):
        memory.claim(vec_regs[i], INIT_CHAR, f"vec_{i}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*vec_regs, ans_reg):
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

    def ctrl(k: int, r: int) -> None:
        if k == 0:
            zero_and_access(r)
        elif k == 1:
            zero_and_access(y)
            access_any(r)
        elif k == 2:
            zero_and_access(c2)
            access_any(r)

    def reset(r: int, k: int = 1) -> None:
        ctrl(1, r)
        ctrl(2, r)
        ctrl(0, r)
        if k == 0:
            ctrl(1, r)
        elif k == 2:
            ctrl(2, r)

    def load(r: int) -> None:
        ctrl(2, r)
        ctrl(2, r)

    def mask_low4(r: int) -> int:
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

    def uniform(k: int) -> int:
        r = alloc()
        reset(r, k)
        return r

    def unary_ip(r: int, tbl: tuple[int, int, int]) -> int:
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

    def un(src: int, tbl: tuple[int, int, int]) -> int:
        return unary_ip(copy(src), tbl)

    def cz_consume(a_reg: int, b_r: int) -> int:
        load(a_reg)
        access_any(b_r)
        drop(a_reg)
        return b_r

    def shl(r: int) -> int:
        for _ in range(17):
            rotate_reg(r)
        return r

    def s_full(x: int, y_r: int) -> int:
        left = cz_consume(copy(x), un(y_r, (0, 2, 1)))
        left = unary_ip(left, (2, 1, 0))
        right = cz_consume(un(x, (0, 2, 1)), un(y_r, (2, 2, 0)))
        right = unary_ip(right, (0, 2, 1))
        return cz_consume(left, right)

    def g_full(x: int, y_r: int) -> int:
        g = cz_consume(un(x, (0, 2, 1)), un(y_r, (2, 1, 0)))
        return unary_ip(g, (1, 0, 0))

    def s_01(s: int, c: int) -> int:
        left = cz_consume(copy(s), un(c, (0, 2, 1)))
        right = cz_consume(copy(s), un(s, (0, 2, 0)))
        return unary_ip(cz_consume(left, right), (0, 2, 1))

    def g_01(s: int, c: int) -> int:
        return unary_ip(cz_consume(copy(s), copy(c)), (0, 0, 1))

    def keep(v_r: int, m_r: int) -> int:
        left = cz_consume(copy(v_r), un(v_r, (0, 2, 1)))
        right = cz_consume(un(v_r, (1, 1, 2)), un(m_r, (0, 2, 1)))
        right = unary_ip(right, (0, 2, 1))
        return unary_ip(cz_consume(left, right), (0, 2, 1))

    def oradd(x: int, y_r: int) -> int:
        return unary_ip(cz_consume(un(x, (2, 1, 0)), un(y_r, (1, 0, 2))), (1, 2, 0))

    def add_in_loop(x: int, y_r: int, rnds: int) -> int:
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

    def read_into(skip_before: int = 0) -> int:
        dst = alloc()
        reset(tmp_copy, 1)
        reset(dst, 1)
        after = position(laps.lap - 1, "crazy")
        for _ in range(skip_before + 1):
            after = put("input", after)
        access_any(tmp_copy)
        access_any(dst)
        return dst

    def broadcast_t0(r: int) -> int:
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

    def broadcast_t3_is2(r: int) -> int:
        t3 = unary_ip(keep(r, k27), (0, 0, 1))
        t2 = copy(t3)
        rotate_reg(t2)
        t23 = oradd(t3, t2)
        drop(t3)
        drop(t2)
        t01 = copy(t23)
        rotate_reg(t01)
        rotate_reg(t01)
        out_r = mask_low4(oradd(t23, t01))
        drop(t23)
        drop(t01)
        return out_r

    def is_zero4(r: int) -> int:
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

    def eq_const(r: int, k_neg: int) -> int:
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

    def mux_update(reg: RegRef, new_val: RegRef, wr_mask: RegRef) -> None:
        keep_old = mask_low4(un(wr_mask, (1, 0, 0)))
        new_part = keep(new_val, wr_mask)
        old_part = keep(reg, keep_old)
        drop(keep_old)
        updated = oradd(new_part, old_part)
        drop(new_part)
        drop(old_part)
        copy(updated, reg)
        drop(updated)

    def a_gt_b_mask(a_r: RegRef, b_r: RegRef) -> RegRef:
        """Broadcast mask (0 or 40): 1 iff a_r > b_r for ASCII digits '0'..'9'."""
        a_inv = un(a_r, (2, 1, 0))
        a_neg = mask_low4(add_in_loop(a_inv, k1, rounds))
        drop(a_inv)
        diff = mask_low4(add_in_loop(b_r, a_neg, rounds))
        drop(a_neg)
        gt = broadcast_t3_is2(diff)
        drop(diff)
        return gt

    def cond_swap(reg_i: RegRef, reg_j: RegRef, swap_mask: RegRef) -> None:
        old_i = copy(reg_i)
        old_j = copy(reg_j)
        mux_update(reg_i, old_j, swap_mask)
        mux_update(reg_j, old_i, swap_mask)
        drop(old_i)
        drop(old_j)

    op_reg = read_into(skip_before=0)
    r1_reg = read_into(skip_before=1)
    r2_reg = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)

    v1 = resolve_tok(r1_reg)
    drop(r1_reg)
    v2 = resolve_tok(r2_reg)
    drop(r2_reg)

    with sa.scope("vec4_eval") as sc_eval:
        m_set = eq_const(op_reg, k44)     # 'v'
        m_get = eq_const(op_reg, k59)     # 'g'
        m_sort = eq_const(op_reg, k2)     # 'O'
        m_rev = eq_const(op_reg, k80)     # 'R'
        m_sum = eq_const(op_reg, k79)     # 'S'
        m_max = eq_const(op_reg, k4)      # 'M'
        m_min = eq_const(op_reg, k53)     # 'm'
        m_plus = eq_const(op_reg, k38)    # '+'
        m_minus = eq_const(op_reg, k36)   # '-'

        # 1. (v i x) write vec[i] := v2
        for vr, k_i in zip(vec_regs, k_idx):
            m_slot = eq_const(v1, k_i)
            wr = keep(m_set, m_slot)
            drop(m_slot)
            mux_update(vr, v2, wr)
            drop(wr)

        # 2. (O _ _) 5-comparator optimal sorting network in-place on vec[0..3]
        for i, j in ((0, 1), (2, 3), (0, 2), (1, 3), (1, 2)):
            gt = a_gt_b_mask(vec_regs[i], vec_regs[j])
            sw = keep(m_sort, gt)
            drop(gt)
            cond_swap(vec_regs[i], vec_regs[j], sw)
            drop(sw)

        # 3. (R _ _) in-place reverse vec[0]<->vec[3], vec[1]<->vec[2]
        cond_swap(vec_regs[0], vec_regs[3], m_rev)
        cond_swap(vec_regs[1], vec_regs[2], m_rev)

        # 4. (g i _) read vec[i]
        get_val = uniform(0)
        for vr, k_i in zip(vec_regs, k_idx):
            m_slot = eq_const(v1, k_i)
            part = keep(vr, m_slot)
            drop(m_slot)
            nxt = oradd(get_val, part)
            drop(get_val)
            drop(part)
            get_val = nxt

        # 5. (S _ _) sum of vec[0..3] digits + '0'
        sum_acc = copy(vec_regs[0])
        for vr in vec_regs[1:]:
            d_i = mask_low4(add_in_loop(vr, k33, rounds))
            nxt_s = mask_low4(add_in_loop(sum_acc, d_i, rounds))
            drop(d_i)
            drop(sum_acc)
            sum_acc = nxt_s

        # 6. (M _ _) max and (m _ _) min across vec[0..3]
        max_acc = copy(vec_regs[0])
        min_acc = copy(vec_regs[0])
        for vr in vec_regs[1:]:
            gt_max = a_gt_b_mask(vr, max_acc)
            mux_update(max_acc, vr, gt_max)
            drop(gt_max)
            gt_min = a_gt_b_mask(min_acc, vr)
            mux_update(min_acc, vr, gt_min)
            drop(gt_min)

        # 7. (+ a b) and (- a b)
        y_plus = mask_low4(add_in_loop(v2, k33, rounds))
        res_add = mask_low4(add_in_loop(v1, y_plus, rounds))
        drop(y_plus)

        v2_comp = mask_low4(un(v2, (2, 1, 0)))
        y_minus = mask_low4(add_in_loop(v2_comp, k49, rounds))
        drop(v2_comp)
        res_sub = mask_low4(add_in_loop(v1, y_minus, rounds))
        drop(y_minus)

        # Combine selected result
        m_or = oradd(m_sort, m_rev)
        drop(m_sort)
        drop(m_rev)

        res = keep(v2, m_set)
        drop(m_set)

        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        res = acc_term(res, get_val, m_get)
        drop(get_val)
        drop(m_get)
        res = acc_term(res, vec_regs[0], m_or)
        drop(m_or)
        res = acc_term(res, sum_acc, m_sum)
        drop(sum_acc)
        drop(m_sum)
        res = acc_term(res, max_acc, m_max)
        drop(max_acc)
        drop(m_max)
        res = acc_term(res, min_acc, m_min)
        drop(min_acc)
        drop(m_min)
        res = acc_term(res, res_add, m_plus)
        drop(res_add)
        drop(m_plus)
        res = acc_term(res, res_sub, m_minus)
        drop(res_sub)
        drop(m_minus)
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
    return LispVec4Repl(
        image,
        {"ANS": ans_reg, "V0": vec_regs[0], "C2": c2, "M80": m80, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
