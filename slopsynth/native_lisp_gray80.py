"""H97: Re-executable fixed19 2-digit (`00..80`) 7-Bit Binary Gray Code, Bit-Reversal & MSB/LSB REPL.

Performs single-pass 7-bit binary decomposition over native 4-trit ternary
operands ``00..80`` in 9-byte frames ``(op ab __)`` with ``ANS`` (``!!``),
compiled under StrictAlloc with Zig 0.16 sparse image materialization (H71):

    (G ab __) -> binary-to-Gray: (a ^ (a >> 1)) mod 81
    (D ab __) -> Gray-to-binary decode (prefix XOR of 7 bits, mod 81)
    (V ab __) -> 6-bit bit-reversal of (a & 63)
    (M ab __) -> MSB 1-based bit index (1..7, or 00 if a == 0)
    (L ab __) -> LSB isolated power of 2 (a & -a: 1, 2, 4, 8, 16, 32, 64, or 00)
    (N ab __) -> 6-bit bitwise NOT: (~a) & 63
    (S ab __) -> 6-bit 3-bit half-swap: ((a & 7) << 3) | ((a >> 3) & 7)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ._native_eval_add import UNARY
from .cycles import PAIR_GAP, jump_cell, padding, pair_cell, pair_residue
from .native_asm import LAP, STEP, Conflict, Laps, Memory, bootstrap, once, seed as byte_seed
from .native_ir_loop import EOF_WORD, TABLE_LAPS
from .strict_alloc import RegRef, StrictAlloc, reg_addr
from .zig_accel import materialize_to_file

LOWERING = "fixed19-native-lisp-gray80-v1"
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes) -> bytes:
    """Expected stdout of the H97 2-digit Gray code, bit-reversal & MSB/LSB REPL."""
    ans = 0
    out = bytearray()
    idx = 0
    while idx < len(stdin):
        if stdin[idx] == 0:
            break
        if idx + 9 > len(stdin):
            break
        op = stdin[idx + 1]

        if stdin[idx + 3] == ord("!"):
            a = ans
        else:
            a = ((stdin[idx + 3] - 48) * 10 + (stdin[idx + 4] - 48)) % 81

        if op == ord("G"):
            res = (a ^ (a >> 1)) % 81
        elif op == ord("D"):
            x = a
            x ^= x >> 1
            x ^= x >> 2
            x ^= x >> 4
            res = x % 81
        elif op == ord("V"):
            r = 0
            for k in range(6):
                if (a >> k) & 1:
                    r |= 1 << (5 - k)
            res = r
        elif op == ord("M"):
            res = a.bit_length()
        elif op == ord("L"):
            res = a & -a
        elif op == ord("N"):
            res = (~a) & 63
        elif op == ord("S"):
            res = ((a & 7) << 3) | ((a >> 3) & 7)
        else:
            res = 0
        ans = res
        out.append(48 + res // 10)
        out.append(48 + res % 10)
        idx += 9
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispGray80Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_gray80(rounds: int = 3, params: dict[str, int] | None = None) -> LispGray80Repl:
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
    k2 = claim_const(2, "k2")
    k3 = claim_const(3, "k3")     # 3, also -78 mod 81 ('N')
    k4 = claim_const(4, "k4")     # 4, also -77 mod 81 ('M')
    k5 = claim_const(5, "k5")     # 5, also -76 mod 81 ('L')
    k6 = claim_const(6, "k6")
    k7 = claim_const(7, "k7")
    k8 = claim_const(8, "k8")
    k10 = claim_const(10, "k10")  # 10, also -71 mod 81 ('G')
    k13 = claim_const(13, "k13")  # -68 mod 81 ('D')
    k16 = claim_const(16, "k16")
    k17 = claim_const(17, "k17")  # -64 mod 81
    k27 = claim_const(27, "k27")
    k31 = claim_const(31, "k31")  # -50 mod 81
    k32 = claim_const(32, "k32")
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k48 = claim_const(48, "k48")  # '0', -33 ('!')
    k49 = claim_const(49, "k49")  # -32 mod 81
    k61 = claim_const(61, "k61")  # -20 mod 81
    k64 = claim_const(64, "k64")
    k65 = claim_const(65, "k65")  # -16 mod 81
    k71 = claim_const(71, "k71")  # -10 mod 81
    k73 = claim_const(73, "k73")  # -8 mod 81
    k76 = claim_const(76, "k76")  # -86 mod 81 ('V')
    k77 = claim_const(77, "k77")  # -4 mod 81
    k79 = claim_const(79, "k79")  # -2 mod 81, also -83 mod 81 ('S')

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

    def or_bool(a: RegRef, b: RegRef) -> RegRef:
        raw = oradd(a, b)
        out = mask_low4(un(raw, (0, 1, 1)))
        drop(raw)
        return out

    def xor_bool(a: RegRef, b: RegRef) -> RegRef:
        ab_and = keep(a, b)
        ab_or = or_bool(a, b)
        not_and = mask_low4(un(ab_and, (1, 0, 0)))
        drop(ab_and)
        out = keep(ab_or, not_and)
        drop(ab_or)
        drop(not_and)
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

    def mux_select(mask: RegRef, a_if_1: RegRef, b_if_0: RegRef) -> RegRef:
        not_m = mask_low4(un(mask, (1, 0, 0)))
        pa = keep(a_if_1, mask)
        pb = keep(b_if_0, not_m)
        drop(not_m)
        out = oradd(pa, pb)
        drop(pa)
        drop(pb)
        return out

    def extract_bit(rem_r: RegRef, k_neg_w: int) -> tuple[RegRef, RegRef]:
        s = add_in_loop(rem_r, k_neg_w, 4)
        s_rot = copy(s)
        for _ in range(4):
            rotate_reg(s_rot)
        t4 = unary_ip(keep(s_rot, k1), (0, 1, 0))
        drop(s_rot)
        bit_m = broadcast_t0(t4)
        drop(t4)
        rem_sub = mask_low4(s)
        new_rem = mux_select(bit_m, rem_sub, rem_r)
        drop(rem_sub)
        drop(rem_r)
        return bit_m, new_rem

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

    def acc_add(acc_r: RegRef, k_weight: int, mask_r: RegRef) -> RegRef:
        term = keep(k_weight, mask_r)
        nxt = mask_low4(add_in_loop(acc_r, term, rounds))
        drop(acc_r)
        drop(term)
        return nxt

    def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
        term = keep(val_r, mask_r)
        out = oradd(acc_r, term)
        drop(acc_r)
        drop(term)
        return out

    # Read 9-byte frame `(op ab __)`
    op_reg = read_into(skip_before=0)
    a_val = read_2digit(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    last = put("input", last)  # space
    last = put("input", last)  # '_'
    last = put("input", last)  # '_'
    put("input", last)         # ')'

    with sa.scope("gray80_eval") as sc_eval:
        res_gray = uniform(0)
        res_gdec = uniform(0)
        res_rev6 = uniform(0)
        res_msb = uniform(0)
        res_lsb = uniform(0)
        res_not6 = uniform(0)
        res_swap = uniform(0)

        prev_b = uniform(0)
        gdec_b = uniform(0)
        seen_msb = uniform(0)
        rem_a = copy(a_val)

        # (k_neg_w or None, k_w, k_msb_idx, k_rev_w or None, k_swap_w or None)
        bit_specs = (
            (k17, k64, k7, None, None),
            (k49, k32, k6, k1, k4),
            (k65, k16, k5, k2, k2),
            (k73, k8, k4, k4, k1),
            (k77, k4, k3, k8, k32),
            (k79, k2, k2, k16, k16),
            (None, k1, k1, k32, k8),
        )
        for k_neg_w, k_w, k_idx, k_rev_w, k_swap_w in bit_specs:
            if k_neg_w is not None:
                bk, rem_a = extract_bit(rem_a, k_neg_w)
            else:
                bk = broadcast_t0(rem_a)
                drop(rem_a)

            # Gray encode: g_k = b_k XOR prev_b
            gk = xor_bool(bk, prev_b)
            res_gray = acc_add(res_gray, k_w, gk)
            drop(gk)
            drop(prev_b)
            prev_b = copy(bk)

            # Gray decode: running prefix XOR
            nxt_gd = xor_bool(gdec_b, bk)
            drop(gdec_b)
            gdec_b = nxt_gd
            res_gdec = acc_add(res_gdec, k_w, gdec_b)

            # MSB 1-based index (first set bit from MSB)
            not_seen = mask_low4(un(seen_msb, (1, 0, 0)))
            take_msb = keep(bk, not_seen)
            drop(not_seen)
            res_msb = acc_add(res_msb, k_idx, take_msb)
            drop(take_msb)
            nxt_seen = or_bool(seen_msb, bk)
            drop(seen_msb)
            seen_msb = nxt_seen

            # LSB isolated power of 2 (last set bit wins)
            nxt_lsb = mux_select(bk, k_w, res_lsb)
            drop(res_lsb)
            res_lsb = nxt_lsb

            # 6-bit operations (bits 5..0)
            if k_rev_w is not None and k_swap_w is not None:
                res_rev6 = acc_add(res_rev6, k_rev_w, bk)
                not_bk = mask_low4(un(bk, (1, 0, 0)))
                res_not6 = acc_add(res_not6, k_w, not_bk)
                drop(not_bk)
                res_swap = acc_add(res_swap, k_swap_w, bk)

            drop(bk)

        drop(prev_b)
        drop(gdec_b)
        drop(seen_msb)

        m_gray = eq_const(op_reg, k10)  # 'G'
        m_gdec = eq_const(op_reg, k13)  # 'D'
        m_rev6 = eq_const(op_reg, k76)  # 'V'
        m_msb = eq_const(op_reg, k4)    # 'M'
        m_lsb = eq_const(op_reg, k5)    # 'L'
        m_not6 = eq_const(op_reg, k3)   # 'N'
        m_swap = eq_const(op_reg, k79)  # 'S'

        res = keep(res_gray, m_gray)
        res = acc_term(res, res_gdec, m_gdec)
        res = acc_term(res, res_rev6, m_rev6)
        res = acc_term(res, res_msb, m_msb)
        res = acc_term(res, res_lsb, m_lsb)
        res = acc_term(res, res_not6, m_not6)
        res = acc_term(res, res_swap, m_swap)

        for dm in (
            m_gray, m_gdec, m_rev6, m_msb, m_lsb, m_not6, m_swap,
            res_gray, res_gdec, res_rev6, res_msb, res_lsb, res_not6, res_swap,
        ):
            drop(dm)
        sc_eval.keep(res)

    drop(op_reg)
    drop(a_val)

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
    patches: dict[int, int] = {}
    for address, (value, _) in memory.cells.items():
        if address > end:
            raise Conflict("data beyond the code")
        patches[address] = value
    for name, at in pairs:
        for offset, first in ((0, True), (PAIR_GAP, False)):
            pos = at + offset
            if pos in patches:
                raise Conflict("loop cells overlap")
            patches[pos] = pair_cell(name, pos, first)
    for at in (jump_a, jump_b):
        if at in patches:
            raise Conflict("jump overlaps")
        patches[at] = jump_cell(at)

    return LispGray80Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
