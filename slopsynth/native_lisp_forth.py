"""H67: Re-executable fixed19 4-Slot Forth Stack Machine Mini-Lisp VM.

Implements a 4-deep top-aligned data stack ``S[0..3]`` (``S[0]`` = top of stack,
single ASCII digits ``'0'..'9'``, initialized to ``'0'``), stack depth ``sp``
(``'0'..'4'``), and ``ANS`` (``!``), compiled under StrictAlloc with
generation-tagged handles and scope leak checks.

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS``):

    (p x _) -> PUSH x onto stack, sp := min(4, sp + 1), emit x
    (k _ _) -> POP top of stack, sp := max(0, sp - 1), emit popped value
    (d _ _) -> DUP: push S[0], sp := min(4, sp + 1), emit S[0]
    (w _ _) -> SWAP: swap S[0] <-> S[1], emit new S[0]
    (o _ _) -> OVER: push S[1], sp := min(4, sp + 1), emit new S[0]
    (r _ _) -> ROT: ( a b c -- b c a ) on top 3, emit new S[0]
    (+ _ _) -> pop b=S[0], a=S[1], push a + b, emit result
    (- _ _) -> pop b=S[0], a=S[1], push a - b, emit result
    (* _ _) -> pop b=S[0], a=S[1], push a * b, emit result
    (m _ _) -> pop b=S[0], a=S[1], push min(a, b), emit result
    (M _ _) -> pop b=S[0], a=S[1], push max(a, b), emit result
    (n _ _) -> DEPTH: emit sp ('0'..'4')
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ._native_eval_add import UNARY
from .cycles import PAIR_GAP, jump_cell, padding, pair_cell, pair_residue
from .native_asm import LAP, STEP, Conflict, Laps, Memory, bootstrap, once, seed as byte_seed
from .native_ir_loop import EOF_WORD, TABLE_LAPS
from .strict_alloc import RegRef, StrictAlloc, reg_addr

LOWERING = "fixed19-native-lisp-forth-v1"
INIT_CHAR = ord("0")
STACK_SLOTS = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H67 4-slot Forth Stack Machine VM."""
    stk = [initial] * STACK_SLOTS  # stk[0] = top
    sp = 0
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
        v1 = ans if r1 == ord("!") else r1
        a, b = stk[1], stk[0]
        if op == ord("p"):
            stk = [v1, stk[0], stk[1], stk[2]]
            sp = min(STACK_SLOTS, sp + 1)
            res = stk[0]
        elif op == ord("k"):
            res = stk[0]
            stk = [stk[1], stk[2], stk[3], initial]
            sp = max(0, sp - 1)
        elif op == ord("d"):
            stk = [stk[0], stk[0], stk[1], stk[2]]
            sp = min(STACK_SLOTS, sp + 1)
            res = stk[0]
        elif op == ord("w"):
            stk[0], stk[1] = stk[1], stk[0]
            res = stk[0]
        elif op == ord("o"):
            stk = [stk[1], stk[0], stk[1], stk[2]]
            sp = min(STACK_SLOTS, sp + 1)
            res = stk[0]
        elif op == ord("r"):
            # Forth ROT: ( a b c -- b c a ) where c=stk[0], b=stk[1], a=stk[2]
            stk[0], stk[1], stk[2] = stk[2], stk[0], stk[1]
            res = stk[0]
        elif op in (ord("+"), ord("-"), ord("*"), ord("m"), ord("M")):
            if op == ord("+"):
                res = (a + (b - 48)) % 81
            elif op == ord("-"):
                res = (a - (b - 48)) % 81
            elif op == ord("*"):
                res = (48 + (((a - 48) % 81) * ((b - 48) % 81))) % 81
            elif op == ord("m"):
                res = a if a < b else b
            else:
                res = b if a < b else a
            stk = [res, stk[2], stk[3], initial]
            sp = max(0, sp - 1)
        elif op == ord("n"):
            res = 48 + sp
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispForthRepl:
    image: bytes
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)


def build_lisp_forth(rounds: int = 3, params: dict[str, int] | None = None) -> LispForthRepl:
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
    k4 = claim_const(4, "k4")     # -77 mod 81 ('M')
    k27 = claim_const(27, "k27")
    k29 = claim_const(29, "k29")  # -52 mod 81 ('4')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k36 = claim_const(36, "k36")  # -45 mod 81 ('-')
    k38 = claim_const(38, "k38")  # -43 mod 81 ('+')
    k39 = claim_const(39, "k39")  # -42 mod 81 ('*')
    k43 = claim_const(43, "k43")  # -119 mod 81 ('w')
    k48 = claim_const(48, "k48")  # -33 mod 81 ('!'), +'0'
    k49 = claim_const(49, "k49")  # +49 (sub offset)
    k50 = claim_const(50, "k50")  # -112 mod 81 ('p')
    k51 = claim_const(51, "k51")  # -111 mod 81 ('o')
    k52 = claim_const(52, "k52")  # -110 mod 81 ('n')
    k53 = claim_const(53, "k53")  # -109 mod 81 ('m')
    k55 = claim_const(55, "k55")  # -107 mod 81 ('k')
    k62 = claim_const(62, "k62")  # -100 mod 81 ('d')
    k80 = claim_const(80, "k80")  # -1 mod 81
    # 'r' (114): -114 mod 81 = 48 -> SAME as k48! No extra constant needed!

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    stk_regs = [reg_pool.pop(0) for _ in range(STACK_SLOTS)]
    sp_reg = reg_pool.pop(0)
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(STACK_SLOTS):
        memory.claim(stk_regs[i], INIT_CHAR, f"stk_{i}")
    memory.claim(sp_reg, INIT_CHAR, "sp_reg")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*stk_regs, sp_reg, ans_reg):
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

    def broadcast_t3_is2(r: RegRef) -> RegRef:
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
        a_inv = un(a_r, (2, 1, 0))
        a_neg = mask_low4(add_in_loop(a_inv, k1, rounds))
        drop(a_inv)
        diff = mask_low4(add_in_loop(b_r, a_neg, rounds))
        drop(a_neg)
        gt = broadcast_t3_is2(diff)
        drop(diff)
        return gt

    def mul_digits(a_char: RegRef, b_char: RegRef) -> RegRef:
        a_scaled = mask_low4(add_in_loop(a_char, k33, rounds))
        b_cur = mask_low4(add_in_loop(b_char, k33, rounds))
        prod = uniform(0)
        for step in range(3):
            t0 = keep(b_cur, k1)
            eq1_b0 = un(t0, (0, 1, 0))
            drop(t0)
            m1 = broadcast_t0(eq1_b0)
            drop(eq1_b0)
            k_1 = keep(a_scaled, m1)
            drop(m1)
            new_prod = mask_low4(add_in_loop(prod, k_1, rounds))
            drop(prod)
            drop(k_1)
            prod = new_prod

            t0_2 = keep(b_cur, k1)
            eq2_b0 = un(t0_2, (0, 0, 1))
            drop(t0_2)
            m2 = broadcast_t0(eq2_b0)
            drop(eq2_b0)
            a_x2 = mask_low4(add_in_loop(a_scaled, a_scaled, rounds))
            k_2 = keep(a_x2, m2)
            drop(m2)
            drop(a_x2)
            new_prod = mask_low4(add_in_loop(prod, k_2, rounds))
            drop(prod)
            drop(k_2)
            prod = new_prod
            if step < 2:
                shl(a_scaled)
                rotate_reg(b_cur)
        drop(a_scaled)
        drop(b_cur)
        res = mask_low4(add_in_loop(prod, k48, rounds))
        drop(prod)
        return res

    # Read 7-byte frame `(op a b)` (ignore b, consume closing ')')
    op_reg = read_into(skip_before=0)
    r1_reg = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    last = put("input", last)  # space
    last = put("input", last)  # b
    put("input", last)         # ')'

    v1 = resolve_tok(r1_reg)
    drop(r1_reg)

    with sa.scope("forth_eval") as sc_eval:
        m_push = eq_const(op_reg, k50)   # 'p'
        m_pop = eq_const(op_reg, k55)    # 'k'
        m_dup = eq_const(op_reg, k62)    # 'd'
        m_swap = eq_const(op_reg, k43)   # 'w'
        m_over = eq_const(op_reg, k51)   # 'o'
        m_rot = eq_const(op_reg, k48)    # 'r' (-114 mod 81 = 48)
        m_plus = eq_const(op_reg, k38)   # '+'
        m_minus = eq_const(op_reg, k36)  # '-'
        m_mul = eq_const(op_reg, k39)    # '*'
        m_min = eq_const(op_reg, k53)    # 'm'
        m_max = eq_const(op_reg, k4)     # 'M'
        m_dep = eq_const(op_reg, k52)    # 'n'

        # Snapshot current stack top 3
        old0 = copy(stk_regs[0])
        old1 = copy(stk_regs[1])
        old2 = copy(stk_regs[2])
        old3 = copy(stk_regs[3])

        # Compute binary ops on (a=old1, b=old0)
        b_dig = mask_low4(add_in_loop(old0, k33, rounds))
        res_add = mask_low4(add_in_loop(old1, b_dig, rounds))
        drop(b_dig)

        b_comp = mask_low4(un(old0, (2, 1, 0)))
        b_neg = mask_low4(add_in_loop(b_comp, k49, rounds))
        drop(b_comp)
        res_sub = mask_low4(add_in_loop(old1, b_neg, rounds))
        drop(b_neg)

        res_mul = mul_digits(old1, old0)

        a_gt_b = a_gt_b_mask(old1, old0)
        res_max = copy(old0)
        mux_update(res_max, old1, a_gt_b)
        res_min = copy(old1)
        mux_update(res_min, old0, a_gt_b)
        drop(a_gt_b)

        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        # Combine binary result and m_bin mask
        bin_res = keep(res_add, m_plus)
        drop(res_add)
        bin_res = acc_term(bin_res, res_sub, m_minus)
        drop(res_sub)
        bin_res = acc_term(bin_res, res_mul, m_mul)
        drop(res_mul)
        bin_res = acc_term(bin_res, res_min, m_min)
        drop(res_min)
        bin_res = acc_term(bin_res, res_max, m_max)
        drop(res_max)

        m_b1 = oradd(m_plus, m_minus)
        drop(m_plus)
        drop(m_minus)
        m_b2 = oradd(m_mul, m_min)
        drop(m_mul)
        drop(m_min)
        m_b3 = oradd(m_b1, m_b2)
        drop(m_b1)
        drop(m_b2)
        m_bin = oradd(m_b3, m_max)
        drop(m_b3)
        drop(m_max)

        # Group push-like ops (p, d, o) and shrink-like ops (k, bin)
        m_pd = oradd(m_push, m_dup)
        m_push_any = oradd(m_pd, m_over)
        drop(m_pd)
        m_shrink = oradd(m_pop, m_bin)

        # Push value for push-like ops: v1 (p), old0 (d), old1 (o)
        push_val = keep(v1, m_push)
        push_val = acc_term(push_val, old0, m_dup)
        push_val = acc_term(push_val, old1, m_over)

        # Update stack slots S[0..3]:
        # 1. Push-like (p, d, o): S3=old2, S2=old1, S1=old0, S0=push_val
        mux_update(stk_regs[3], old2, m_push_any)
        mux_update(stk_regs[2], old1, m_push_any)
        mux_update(stk_regs[1], old0, m_push_any)
        mux_update(stk_regs[0], push_val, m_push_any)
        drop(push_val)

        # 2. Pop (k): S0=old1, S1=old2, S2=old3, S3='0'
        zero_c = copy(k48)
        mux_update(stk_regs[0], old1, m_pop)
        mux_update(stk_regs[1], old2, m_pop)
        mux_update(stk_regs[2], old3, m_pop)
        mux_update(stk_regs[3], zero_c, m_pop)

        # 3. Binary op (m_bin): S0=bin_res, S1=old2, S2=old3, S3='0'
        mux_update(stk_regs[0], bin_res, m_bin)
        mux_update(stk_regs[1], old2, m_bin)
        mux_update(stk_regs[2], old3, m_bin)
        mux_update(stk_regs[3], zero_c, m_bin)
        drop(zero_c)
        drop(bin_res)

        # 4. SWAP (w): S0=old1, S1=old0
        mux_update(stk_regs[0], old1, m_swap)
        mux_update(stk_regs[1], old0, m_swap)

        # 5. ROT (r): S0=old2, S1=old0, S2=old1
        mux_update(stk_regs[0], old2, m_rot)
        mux_update(stk_regs[1], old0, m_rot)
        mux_update(stk_regs[2], old1, m_rot)

        # Update sp:
        #   if m_push_any and sp != '4': sp := sp + 1
        #   if m_shrink and sp != '0': sp := sp - 1
        sp_is4 = eq_const(sp_reg, k29)
        sp_lt4 = mask_low4(un(sp_is4, (1, 0, 0)))
        drop(sp_is4)
        do_inc = keep(m_push_any, sp_lt4)
        drop(sp_lt4)
        sp_inc = mask_low4(add_in_loop(sp_reg, k1, rounds))
        mux_update(sp_reg, sp_inc, do_inc)
        drop(do_inc)
        drop(sp_inc)

        sp_is0 = eq_const(sp_reg, k33)
        sp_gt0 = mask_low4(un(sp_is0, (1, 0, 0)))
        drop(sp_is0)
        do_dec = keep(m_shrink, sp_gt0)
        drop(sp_gt0)
        sp_dec = mask_low4(add_in_loop(sp_reg, k80, rounds))
        mux_update(sp_reg, sp_dec, do_dec)
        drop(do_dec)
        drop(sp_dec)

        # Output:
        #   m_pop -> old0
        #   m_dep -> sp_reg
        #   (p, d, o, w, r, bin) -> stk_regs[0]
        m_wr = oradd(m_swap, m_rot)
        m_pb = oradd(m_push_any, m_bin)
        m_emit_top = oradd(m_wr, m_pb)
        drop(m_wr)
        drop(m_pb)

        res = keep(old0, m_pop)
        res = acc_term(res, sp_reg, m_dep)
        res = acc_term(res, stk_regs[0], m_emit_top)

        drop(m_push)
        drop(m_pop)
        drop(m_dup)
        drop(m_swap)
        drop(m_over)
        drop(m_rot)
        drop(m_dep)
        drop(m_bin)
        drop(m_push_any)
        drop(m_shrink)
        drop(m_emit_top)
        drop(old0)
        drop(old1)
        drop(old2)
        drop(old3)
        sc_eval.keep(res)

    drop(op_reg)
    drop(v1)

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
    return LispForthRepl(
        image,
        {"ANS": ans_reg, "S0": stk_regs[0], "SP": sp_reg, "C2": c2, "M80": m80, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
