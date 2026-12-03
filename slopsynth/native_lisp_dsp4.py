"""H83: Re-executable fixed19 4-Tap FIR / Moving-Difference & Min/Max DSP Filter VM.

Maintains a 4-tap streaming shift register ``X[0..3]`` (newest sample ``X[0]``,
oldest ``X[3]``, initialized to ``'0'``) and ``ANS`` (``!``), compiled under
StrictAlloc with Zig 0.16 sparse image materialization (H71).

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS`` on operand ``a``):

    (i v _) -> shift-in sample v: X[3]=X[2], X[2]=X[1], X[1]=X[0], X[0]=v; emit X[0]
    (s _ _) -> 4-tap boxcar sum: emit '0' + (X[0]-'0') + (X[1]-'0') + (X[2]-'0') + (X[3]-'0')
    (d _ _) -> 1st-order backward difference: emit (X[0] - (X[1] - '0')) % 81
    (w _ _) -> weighted FIR: emit '0' + 2*(X[0]-'0') + (X[1]-'0') + (X[2]-'0')
    (m _ _) -> 4-tap max: emit max(X[0..3])
    (n _ _) -> 4-tap min: emit min(X[0..3])
    (g k _) -> inspect tap X[k] (k in '0'..'3')
    (z _ _) -> zero all 4 taps to '0', emit '0'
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

LOWERING = "fixed19-native-lisp-dsp4-v1"
INIT_CHAR = ord("0")
TAPS = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H83 4-tap FIR / DSP filter VM."""
    x = [initial] * TAPS
    ans = initial
    out = bytearray()
    idx = 0
    while idx < len(stdin):
        if stdin[idx] == 0:
            break
        if idx + 7 > len(stdin):
            break
        op = stdin[idx + 1]
        a_tok = stdin[idx + 3]
        v1 = ans if a_tok == ord("!") else a_tok
        if op == ord("i"):
            x = [v1 % 81, x[0], x[1], x[2]]
            res = x[0]
        elif op == ord("s"):
            res = (48 + sum((c - 48) % 81 for c in x)) % 81
        elif op == ord("d"):
            res = (x[0] - (x[1] - 48)) % 81
        elif op == ord("w"):
            res = (48 + 2 * ((x[0] - 48) % 81) + ((x[1] - 48) % 81) + ((x[2] - 48) % 81)) % 81
        elif op == ord("m"):
            res = max(x)
        elif op == ord("n"):
            res = min(x)
        elif op == ord("g"):
            k = a_tok - 48
            res = x[k] if 0 <= k < TAPS else 0
        elif op == ord("z"):
            x = [initial] * TAPS
            res = initial
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispDsp4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_dsp4(rounds: int = 3, params: dict[str, int] | None = None) -> LispDsp4Repl:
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
    k27 = claim_const(27, "k27")
    k30 = claim_const(30, "k30")  # -51 mod 81 ('3')
    k31 = claim_const(31, "k31")  # -50 mod 81 ('2')
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k40 = claim_const(40, "k40")  # -122 mod 81 ('z')
    k43 = claim_const(43, "k43")  # -119 mod 81 ('w')
    k47 = claim_const(47, "k47")  # -115 mod 81 ('s')
    k48 = claim_const(48, "k48")  # '0', -33 ('!')
    k49 = claim_const(49, "k49")  # sub offset
    k52 = claim_const(52, "k52")  # -110 mod 81 ('n')
    k53 = claim_const(53, "k53")  # -109 mod 81 ('m')
    k57 = claim_const(57, "k57")  # -105 mod 81 ('i')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k62 = claim_const(62, "k62")  # -100 mod 81 ('d')
    k_idx = (k33, k32, k31, k30)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    tap_regs = [reg_pool.pop(0) for _ in range(TAPS)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(TAPS):
        memory.claim(tap_regs[i], INIT_CHAR, f"tap_{i}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*tap_regs, ans_reg):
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

    def minmax2(a: RegRef, b: RegRef) -> tuple[RegRef, RegRef]:
        b_inv = un(b, (2, 1, 0))
        b_neg = mask_low4(add_in_loop(b_inv, k1, rounds))
        drop(b_inv)
        diff = mask_low4(add_in_loop(a, b_neg, rounds))
        drop(b_neg)
        a_lt_b = broadcast_t3_is2(diff)
        drop(diff)
        mn = mux_select(a_lt_b, a, b)
        mx = mux_select(a_lt_b, b, a)
        drop(a_lt_b)
        return mn, mx

    # Read 7-byte frame `(op a b)`
    op_reg = read_into(skip_before=0)
    a_tok = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    last = put("input", last)  # space
    last = put("input", last)  # b
    put("input", last)         # ')'

    v1 = resolve_tok(a_tok)

    with sa.scope("dsp4_eval") as sc_eval:
        m_in = eq_const(op_reg, k57)    # 'i'
        m_sum = eq_const(op_reg, k47)   # 's'
        m_dif = eq_const(op_reg, k62)   # 'd'
        m_fir = eq_const(op_reg, k43)   # 'w'
        m_max = eq_const(op_reg, k53)   # 'm'
        m_min = eq_const(op_reg, k52)   # 'n'
        m_get = eq_const(op_reg, k59)   # 'g'
        m_zro = eq_const(op_reg, k40)   # 'z'

        # 1. Shift-in (i v _) from oldest to newest, then zero (z _ _)
        mux_update(tap_regs[3], tap_regs[2], m_in)
        mux_update(tap_regs[2], tap_regs[1], m_in)
        mux_update(tap_regs[1], tap_regs[0], m_in)
        mux_update(tap_regs[0], v1, m_in)
        for tr in tap_regs:
            mux_update(tr, k48, m_zro)

        # 2. Boxcar sum (s) and weighted FIR (w): 2*X[0] + X[1] + X[2]
        d0 = mask_low4(add_in_loop(tap_regs[0], k33, rounds))
        d1 = mask_low4(add_in_loop(tap_regs[1], k33, rounds))
        d2 = mask_low4(add_in_loop(tap_regs[2], k33, rounds))
        d3 = mask_low4(add_in_loop(tap_regs[3], k33, rounds))

        s01 = mask_low4(add_in_loop(tap_regs[0], d1, rounds))
        s012 = mask_low4(add_in_loop(s01, d2, rounds))
        drop(s01)
        res_sum = mask_low4(add_in_loop(s012, d3, rounds))
        res_fir = mask_low4(add_in_loop(s012, d0, rounds))
        drop(s012)
        drop(d0)
        drop(d1)
        drop(d2)
        drop(d3)

        # 3. 1st-order backward difference (d): X[0] - (X[1] - '0')
        x1_comp = mask_low4(un(tap_regs[1], (2, 1, 0)))
        x1_sub = mask_low4(add_in_loop(x1_comp, k49, rounds))
        drop(x1_comp)
        res_dif = mask_low4(add_in_loop(tap_regs[0], x1_sub, rounds))
        drop(x1_sub)

        # 4. 4-tap min & max
        mn01, mx01 = minmax2(tap_regs[0], tap_regs[1])
        mn23, mx23 = minmax2(tap_regs[2], tap_regs[3])
        res_min, _drop_mx1 = minmax2(mn01, mn23)
        drop(_drop_mx1)
        drop(mn01)
        drop(mn23)
        _drop_mn2, res_max = minmax2(mx01, mx23)
        drop(_drop_mn2)
        drop(mx01)
        drop(mx23)

        # 5. Tap inspect (g k _)
        res_get = uniform(0)
        for tr, ki in zip(tap_regs, k_idx):
            mk = eq_const(a_tok, ki)
            part = keep(tr, mk)
            drop(mk)
            nxt = oradd(res_get, part)
            drop(res_get)
            drop(part)
            res_get = nxt

        # 6. Output mux
        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        res = keep(tap_regs[0], m_in)
        res = acc_term(res, res_sum, m_sum)
        res = acc_term(res, res_dif, m_dif)
        res = acc_term(res, res_fir, m_fir)
        res = acc_term(res, res_max, m_max)
        res = acc_term(res, res_min, m_min)
        res = acc_term(res, res_get, m_get)
        res = acc_term(res, k48, m_zro)

        for dm in (
            m_in, m_sum, m_dif, m_fir, m_max, m_min, m_get, m_zro,
            res_sum, res_dif, res_fir, res_max, res_min, res_get,
        ):
            drop(dm)
        sc_eval.keep(res)

    drop(op_reg)
    drop(a_tok)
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

    return LispDsp4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "X0": tap_regs[0], "X3": tap_regs[3], "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
