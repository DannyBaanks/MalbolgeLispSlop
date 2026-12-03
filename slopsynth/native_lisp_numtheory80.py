"""H68: Re-executable fixed19 2-digit (`00..80`) Number Theory Mini-Lisp REPL.

Supports 9-byte frames ``(op ab cd)`` with exact 00..80 arithmetic and ``!!`` (ANS)
compiled under StrictAlloc (generation-tagged handles + scope leak checks):

    (P ab __) -> isPrime(ab): 01 if ab is prime else 00 (exact 00..80 trial div 2,3,5,7)
    (Q ab __) -> isqrt(ab): floor(sqrt(ab)) (exact 00..08)
    (D ab cd) -> ab // cd (00 if cd == 0, exact 00..80 ternary-shift division)
    (R ab cd) -> ab % cd  (00 if cd == 0, exact 00..80 ternary-shift modulo)
    (M ab cd) -> (ab * cd) % 81
    (S ab __) -> (ab * ab) % 81
    (d ab cd) -> abs(ab - cd)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from ._native_eval_add import UNARY
from .cycles import PAIR_GAP, jump_cell, padding, pair_cell, pair_residue
from .native_asm import LAP, STEP, Conflict, Laps, Memory, bootstrap, once, seed as byte_seed
from .native_ir_loop import EOF_WORD, TABLE_LAPS
from .strict_alloc import RegRef, StrictAlloc, reg_addr

LOWERING = "fixed19-native-lisp-numtheory80-v1"
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 1, "budget": 5589, "P": 68,
    "far": 85 * 243,
}


def _is_prime(n: int) -> int:
    if n < 2:
        return 0
    for d in (2, 3, 5, 7):
        if n > d and n % d == 0:
            return 0
    return 1


def reference(stdin: bytes) -> bytes:
    """Expected stdout of the H68 2-digit (`00..80`) Number Theory REPL."""
    ans = 0
    out = bytearray()
    idx = 0
    while idx < len(stdin):
        if stdin[idx] == 0:
            break
        if idx + 9 > len(stdin):
            break
        op = stdin[idx + 1]

        def parse_2(pos: int) -> int:
            if stdin[pos] == ord("!"):
                return ans
            return ((stdin[pos] - 48) * 10 + (stdin[pos + 1] - 48)) % 81

        a = parse_2(idx + 3)
        b = parse_2(idx + 6)
        if op == ord("P"):
            res = _is_prime(a)
        elif op == ord("Q"):
            res = math.isqrt(a)
        elif op == ord("D"):
            res = (a // b) if b != 0 else 0
        elif op == ord("R"):
            res = (a % b) if b != 0 else 0
        elif op == ord("M"):
            res = (a * b) % 81
        elif op == ord("S"):
            res = (a * a) % 81
        elif op == ord("d"):
            res = abs(a - b)
        else:
            res = 0
        ans = res
        out.append(48 + res // 10)
        out.append(48 + res % 10)
        idx += 9
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispNumTheory80Repl:
    image: bytes
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)


def build_lisp_numtheory80(rounds: int = 3, params: dict[str, int] | None = None) -> LispNumTheory80Repl:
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
    for lag in (-PAIR_GAP, 0, PAIR_GAP):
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
    k_al = 4
    while True:
        step_al = 3**k_al
        aligned = ((jump_a + 1 + step_al - 1) // step_al) * step_al
        if aligned // step_al < 128:
            resume = aligned
            break
        k_al += 1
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
    k2 = claim_const(2, "k2")
    k4 = claim_const(4, "k4")     # -77 mod 81 ('M')
    k5 = claim_const(5, "k5")
    k7 = claim_const(7, "k7")
    k10 = claim_const(10, "k10")
    k13 = claim_const(13, "k13")  # -68 mod 81 ('D')
    k27 = claim_const(27, "k27")
    k31 = claim_const(31, "k31")  # -50 mod 81
    k33 = claim_const(33, "k33")  # -48 mod 81
    k48 = claim_const(48, "k48")  # +'0', -33 mod 81 ('!')
    k61 = claim_const(61, "k61")  # -20 mod 81
    k62 = claim_const(62, "k62")  # -100 mod 81 ('d')
    k71 = claim_const(71, "k71")  # -10 mod 81
    k79 = claim_const(79, "k79")  # -83 mod 81 ('S')
    k80 = claim_const(80, "k80")  # -82 mod 81 ('R')

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    memory.claim(ans_reg, 0, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    sa.mark_live(ans_reg, owner="permanent")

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

    def oradd_consume(x: RegRef, y_r: RegRef) -> RegRef:
        out = oradd(x, y_r)
        drop(x)
        drop(y_r)
        return out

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

    def broadcast_t3_is1(r: RegRef) -> RegRef:
        t3 = unary_ip(keep(r, k27), (0, 1, 0))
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

    def ge_0_to_80(x_r: RegRef, y_r: RegRef) -> RegRef:
        x_t3 = keep(x_r, k27)
        y_t3 = keep(y_r, k27)
        for _ in range(3):
            rotate_reg(x_t3)
            rotate_reg(y_t3)
        yt3_inv = un(y_t3, (2, 1, 0))
        drop(y_t3)
        yt3_neg = mask_low4(add_in_loop(yt3_inv, k1, rounds))
        drop(yt3_inv)
        dt3 = mask_low4(add_in_loop(x_t3, yt3_neg, rounds))
        drop(x_t3)
        drop(yt3_neg)
        hi_eq = is_zero4(dt3)
        hi_lt = broadcast_t3_is2(dt3)
        drop(dt3)

        y_inv = un(y_r, (2, 1, 0))
        y_neg = mask_low4(add_in_loop(y_inv, k1, rounds))
        drop(y_inv)
        d = mask_low4(add_in_loop(x_r, y_neg, rounds))
        drop(y_neg)
        lo_lt = broadcast_t3_is2(d)
        drop(d)
        c_lt_lo = keep(hi_eq, lo_lt)
        drop(hi_eq)
        drop(lo_lt)
        lt = oradd(hi_lt, c_lt_lo)
        drop(hi_lt)
        drop(c_lt_lo)
        ge = mask_low4(un(lt, (1, 0, 0)))
        drop(lt)
        return ge

    def mul_0_to_80(a_r: RegRef, b_r: RegRef) -> RegRef:
        prod = uniform(0)
        a_scaled = copy(a_r)
        b_cur = copy(b_r)
        for step in range(4):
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
            if step < 3:
                shl(a_scaled)
                rotate_reg(b_cur)
        drop(a_scaled)
        drop(b_cur)
        return prod

    def read_2digit(skip_before: int = 0) -> RegRef:
        hi_c = read_into(skip_before=skip_before)
        lo_c = read_into(skip_before=0)
        is_ans = eq_const(hi_c, k48)
        hi = mask_low4(add_in_loop(hi_c, k33, rounds))
        drop(hi_c)
        lo = mask_low4(add_in_loop(lo_c, k33, rounds))
        drop(lo_c)
        hi10 = mul_0_to_80(k10, hi)
        drop(hi)
        num = mask_low4(add_in_loop(hi10, lo, rounds))
        drop(hi10)
        drop(lo)
        pa = keep(ans_reg, is_ans)
        not_ans = mask_low4(un(is_ans, (1, 0, 0)))
        drop(is_ans)
        pb = keep(num, not_ans)
        drop(not_ans)
        drop(num)
        return oradd_consume(pa, pb)

    def div_by_const(a_r: RegRef, k_d: int, shifts_tuple: tuple[int, ...]) -> RegRef:
        rem_c = copy(a_r)
        for shifts in shifts_tuple:
            kd = copy(k_d)
            for _ in range(shifts):
                shl(kd)
            mask_low4(kd)
            kd_inv = un(kd, (2, 1, 0))
            kd_neg = mask_low4(add_in_loop(kd_inv, k1, rounds))
            drop(kd_inv)
            for _ in range(2):
                ge = ge_0_to_80(rem_c, kd)
                d = mask_low4(add_in_loop(rem_c, kd_neg, rounds))
                mux_update(rem_c, d, ge)
                drop(d)
                drop(ge)
            drop(kd)
            drop(kd_neg)
        z = is_zero4(rem_c)
        drop(rem_c)
        return z

    def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
        term = keep(val_r, mask_r)
        out = oradd(acc_r, term)
        drop(acc_r)
        drop(term)
        return out

    # Read 9-byte frame `(op ab cd)`
    op_reg = read_into(skip_before=0)
    a_val = read_2digit(skip_before=1)
    b_val = read_2digit(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)

    acc = uniform(0)

    # 1. (P ab __) Exact isPrime(a_val) on 00..80 via trial division by 2, 3, 5, 7
    with sa.scope("is_prime") as sc_prime:
        is_p = ge_0_to_80(a_val, k2)

        k3_tmp = mask_low4(add_in_loop(k2, k1, rounds))
        le3 = ge_0_to_80(k3_tmp, a_val)
        drop(k3_tmp)
        gt3 = mask_low4(un(le3, (1, 0, 0)))
        drop(le3)
        t0 = keep(a_val, k1)
        div3 = is_zero4(t0)
        drop(t0)
        fac3 = keep(gt3, div3)
        drop(gt3)
        drop(div3)
        not_fac3 = mask_low4(un(fac3, (1, 0, 0)))
        drop(fac3)
        nxt = keep(is_p, not_fac3)
        drop(is_p)
        drop(not_fac3)
        is_p = nxt

        for k_d, sh_tup in ((k2, (3, 2, 1, 0)), (k5, (2, 1, 0)), (k7, (2, 1, 0))):
            le_d = ge_0_to_80(k_d, a_val)
            gt_d = mask_low4(un(le_d, (1, 0, 0)))
            drop(le_d)
            div_d = div_by_const(a_val, k_d, sh_tup)
            fac_d = keep(gt_d, div_d)
            drop(gt_d)
            drop(div_d)
            not_fac_d = mask_low4(un(fac_d, (1, 0, 0)))
            drop(fac_d)
            nxt = keep(is_p, not_fac_d)
            drop(is_p)
            drop(not_fac_d)
            is_p = nxt

        prime_res = keep(is_p, k1)
        drop(is_p)
        sc_prime.keep(prime_res)

    m_prime = eq_const(op_reg, k1)  # 'P'
    acc = acc_term(acc, prime_res, m_prime)
    drop(prime_res)
    drop(m_prime)

    # 2. (Q ab __) Exact isqrt(a_val) on 00..80 via sum_{k=1..8} [a >= k*k]
    with sa.scope("isqrt") as sc_sqrt:
        sq_acc = uniform(0)
        cur_sq = uniform(0)
        cur_odd = copy(k1)
        for _ in range(8):
            nxt_sq = mask_low4(add_in_loop(cur_sq, cur_odd, rounds))
            drop(cur_sq)
            cur_sq = nxt_sq
            ge_sq = ge_0_to_80(a_val, cur_sq)
            inc = keep(ge_sq, k1)
            drop(ge_sq)
            nxt_acc = mask_low4(add_in_loop(sq_acc, inc, rounds))
            drop(sq_acc)
            drop(inc)
            sq_acc = nxt_acc
            nxt_odd = mask_low4(add_in_loop(cur_odd, k2, rounds))
            drop(cur_odd)
            cur_odd = nxt_odd
        drop(cur_sq)
        drop(cur_odd)
        sc_sqrt.keep(sq_acc)

    m_sqrt = is_zero4(op_reg)  # 'Q' (81 mod 81 == 0)
    acc = acc_term(acc, sq_acc, m_sqrt)
    drop(sq_acc)
    drop(m_sqrt)

    # 3. Shared (M ab cd) = a*b % 81 and (S ab __) = a*a % 81
    m_mul = eq_const(op_reg, k4)   # 'M'
    m_sq = eq_const(op_reg, k79)   # 'S'
    rhs_mul = copy(b_val)
    mux_update(rhs_mul, a_val, m_sq)
    prod_val = mul_0_to_80(a_val, rhs_mul)
    drop(rhs_mul)
    m_ms = oradd(m_mul, m_sq)
    drop(m_mul)
    drop(m_sq)
    acc = acc_term(acc, prod_val, m_ms)
    drop(prod_val)
    drop(m_ms)

    # 4. Exact 00..80 divmod (D: a // b, R: a % b; 0 if b == 0)
    with sa.scope("divmod80") as sc_dm:
        b_z = is_zero4(b_val)
        b_nz = mask_low4(un(b_z, (1, 0, 0)))
        drop(b_z)
        q_acc = uniform(0)
        r_acc = copy(a_val)
        for shifts in (3, 2, 1, 0):
            if shifts == 0:
                b_ok_nz = copy(b_nz)
            else:
                hi_chk = copy(b_val)
                for _ in range(4 - shifts):
                    rotate_reg(hi_chk)
                mask_low4(hi_chk)
                b_ok = is_zero4(hi_chk)
                drop(hi_chk)
                b_ok_nz = keep(b_ok, b_nz)
                drop(b_ok)
            kb = copy(b_val)
            q_step = copy(k1)
            for _ in range(shifts):
                shl(kb)
                shl(q_step)
            mask_low4(kb)
            mask_low4(q_step)
            kb_inv = un(kb, (2, 1, 0))
            kb_neg = mask_low4(add_in_loop(kb_inv, k1, rounds))
            drop(kb_inv)
            for _ in range(2):
                ge = ge_0_to_80(r_acc, kb)
                do_sub = keep(b_ok_nz, ge)
                drop(ge)
                r_sub = mask_low4(add_in_loop(r_acc, kb_neg, rounds))
                mux_update(r_acc, r_sub, do_sub)
                drop(r_sub)
                q_inc = keep(q_step, do_sub)
                drop(do_sub)
                q_nxt = mask_low4(add_in_loop(q_acc, q_inc, rounds))
                drop(q_inc)
                drop(q_acc)
                q_acc = q_nxt
            drop(kb)
            drop(kb_neg)
            drop(q_step)
            drop(b_ok_nz)
        r_out = keep(r_acc, b_nz)
        drop(r_acc)
        drop(b_nz)
        sc_dm.keep(q_acc, r_out)

    m_div = eq_const(op_reg, k13)  # 'D'
    acc = acc_term(acc, q_acc, m_div)
    drop(q_acc)
    drop(m_div)

    m_rem = eq_const(op_reg, k80)  # 'R'
    acc = acc_term(acc, r_out, m_rem)
    drop(r_out)
    drop(m_rem)

    # 5. (d ab cd) abs-diff |a - b|
    a_ge_b = ge_0_to_80(a_val, b_val)
    hi_v = copy(b_val)
    mux_update(hi_v, a_val, a_ge_b)
    lo_v = copy(a_val)
    mux_update(lo_v, b_val, a_ge_b)
    drop(a_ge_b)
    drop(a_val)
    drop(b_val)
    lo_inv = un(lo_v, (2, 1, 0))
    drop(lo_v)
    lo_neg = mask_low4(add_in_loop(lo_inv, k1, rounds))
    drop(lo_inv)
    abs_r = mask_low4(add_in_loop(hi_v, lo_neg, rounds))
    drop(hi_v)
    drop(lo_neg)

    m_abs = eq_const(op_reg, k62)  # 'd'
    res = acc_term(acc, abs_r, m_abs)
    drop(abs_r)
    drop(m_abs)
    drop(op_reg)

    copy(res, ans_reg)

    # Convert `res` (0..80) to 2 decimal digits (tens, ones)
    tens = uniform(0)
    rem = copy(res)
    drop(res)

    def div_step(cond_mask: RegRef, k_sub_neg: int, k_ten_inc: int) -> None:
        nonlocal tens, rem
        t_inc = keep(k_ten_inc, cond_mask)
        new_tens = mask_low4(add_in_loop(tens, t_inc, rounds))
        drop(t_inc)
        drop(tens)
        tens = new_tens

        rem_sub = mask_low4(add_in_loop(rem, k_sub_neg, rounds))
        r_a = keep(rem_sub, cond_mask)
        drop(rem_sub)
        not_c = mask_low4(un(cond_mask, (1, 0, 0)))
        r_b = keep(rem, not_c)
        drop(not_c)
        drop(rem)
        rem = oradd(r_a, r_b)
        drop(r_a)
        drop(r_b)

    c54 = broadcast_t3_is2(rem)
    div_step(c54, k31, k5)
    drop(c54)

    for _ in range(2):
        c27 = broadcast_t3_is1(rem)
        div_step(c27, k61, k2)
        drop(c27)

    for _ in range(2):
        rem_m10 = mask_low4(add_in_loop(rem, k71, rounds))
        lt10 = broadcast_t3_is2(rem_m10)
        drop(rem_m10)
        ge10 = mask_low4(un(lt10, (1, 0, 0)))
        drop(lt10)
        div_step(ge10, k71, k1)
        drop(ge10)

    tens_ch = mask_low4(add_in_loop(tens, k48, rounds))
    drop(tens)
    ones_ch = mask_low4(add_in_loop(rem, k48, rounds))
    drop(rem)

    load(tens_ch)
    drop(tens_ch)
    last = position(laps.lap - 1, "crazy")
    put("output", last)

    load(ones_ch)
    drop(ones_ch)
    last = position(laps.lap - 1, "output")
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
    disk_seeds: dict[int, tuple[int, str]] = {}
    for address, value in constants:
        rot_times = byte_seed(value)[1]
        if rot_times > 0:
            disk_seeds[address] = memory.cells[address]
        code.at(address, "rotate", rot_times)
        if rot_times > 0:
            memory.cells[address] = (value, "seed_ready")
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

    for _ in range(5500):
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
        if address in disk_seeds:
            value = disk_seeds[address][0]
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
    return LispNumTheory80Repl(
        image,
        {"C2": c2, "M80": m80, "ANS": ans_reg, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
