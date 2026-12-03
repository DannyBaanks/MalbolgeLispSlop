"""H88: Re-executable fixed19 4-Cell Sorting Network & Order-Statistics VM.

Maintains a 4-cell numeric array ``A[0..3]`` (single ASCII digits ``'0'..'9'``,
initialized to ``'0'``) and ``ANS`` (``!``) with a shared optimal 5-comparator
sorting network, non-destructive order statistics (min, lower/upper median, max),
range, reverse, and frequency count, compiled under StrictAlloc with Zig 0.16
sparse image materialization (H71).

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS`` on operand ``b`` for ``w``
and operand ``a`` for ``c``):

    (w i v) -> write A[i] := v (i in '0'..'3'), emit v
    (g i _) -> get A[i], emit A[i]
    (s _ _) -> sort A[0..3] ascending in-place, emit A[0]
    (r _ _) -> reverse A[0..3] in-place, emit A[0]
    (k i _) -> i-th smallest element of A[0..3] (non-destructive), emit S[i]
    (R _ _) -> range: '0' + (max(A) - min(A)) (non-destructive)
    (c v _) -> count occurrences of v in A[0..3], emit '0' + count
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

LOWERING = "fixed19-native-lisp-stats4-v1"
INIT_CHAR = ord("0")
ARR_LEN = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H88 4-cell sorting network & order-statistics VM."""
    arr = [initial] * ARR_LEN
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
        b_tok = stdin[idx + 5]
        v_a = ans if a_tok == ord("!") else a_tok
        v_b = ans if b_tok == ord("!") else b_tok
        ia = a_tok - 48
        if op == ord("w") and 0 <= ia < ARR_LEN:
            arr[ia] = v_b % 81
            res = arr[ia]
        elif op == ord("g") and 0 <= ia < ARR_LEN:
            res = arr[ia]
        elif op == ord("s"):
            arr.sort()
            res = arr[0]
        elif op == ord("r"):
            arr.reverse()
            res = arr[0]
        elif op == ord("k") and 0 <= ia < ARR_LEN:
            res = sorted(arr)[ia]
        elif op == ord("R"):
            s = sorted(arr)
            res = (48 + (s[3] - s[0])) % 81
        elif op == ord("c"):
            res = 48 + sum(1 for x in arr if x == (v_a % 81))
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispStats4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_stats4(rounds: int = 3, params: dict[str, int] | None = None) -> LispStats4Repl:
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
    k43 = claim_const(43, "k43")  # -119 mod 81 ('w')
    k47 = claim_const(47, "k47")  # -115 mod 81 ('s')
    k48 = claim_const(48, "k48")  # '0', -114 ('r'), -33 ('!')
    k55 = claim_const(55, "k55")  # -107 mod 81 ('k')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k63 = claim_const(63, "k63")  # -99 mod 81 ('c')
    k80 = claim_const(80, "k80")  # -82 mod 81 ('R')
    k_idx = (k33, k32, k31, k30)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    arr_regs = [reg_pool.pop(0) for _ in range(ARR_LEN)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(ARR_LEN):
        memory.claim(arr_regs[i], INIT_CHAR, f"a_{i}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*arr_regs, ans_reg):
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

    def eq_reg(a: RegRef, b: RegRef) -> RegRef:
        comp_b = mask_low4(un(b, (2, 1, 0)))
        diff = mask_low4(add_in_loop(a, comp_b, rounds))
        drop(comp_b)
        m = eq_const(diff, k1)
        drop(diff)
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

    def cas_pair(s_arr: list[RegRef], i: int, j: int) -> None:
        b_inv = un(s_arr[j], (2, 1, 0))
        b_neg = mask_low4(add_in_loop(b_inv, k1, rounds))
        drop(b_inv)
        diff = mask_low4(add_in_loop(s_arr[i], b_neg, rounds))
        drop(b_neg)
        a_lt_b = broadcast_t3_is2(diff)
        drop(diff)
        mn = mux_select(a_lt_b, s_arr[i], s_arr[j])
        mx = mux_select(a_lt_b, s_arr[j], s_arr[i])
        drop(a_lt_b)
        drop(s_arr[i])
        drop(s_arr[j])
        s_arr[i] = mn
        s_arr[j] = mx

    def read_by_idx(regs: list[RegRef], idx_tok: RegRef) -> RegRef:
        acc_v = uniform(0)
        for rg, ki in zip(regs, k_idx):
            mi = eq_const(idx_tok, ki)
            part = keep(rg, mi)
            drop(mi)
            nxt = oradd(acc_v, part)
            drop(acc_v)
            drop(part)
            acc_v = nxt
        return acc_v

    # Read 7-byte frame `(op a b)`
    op_reg = read_into(skip_before=0)
    a_tok = read_into(skip_before=1)
    b_tok = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)  # ')'

    v_a = resolve_tok(a_tok)
    v_b = resolve_tok(b_tok)
    drop(b_tok)

    with sa.scope("stats4_eval") as sc_eval:
        m_wr = eq_const(op_reg, k43)    # 'w'
        m_gt = eq_const(op_reg, k59)    # 'g'
        m_st = eq_const(op_reg, k47)    # 's'
        m_rv = eq_const(op_reg, k48)    # 'r'
        m_rk = eq_const(op_reg, k55)    # 'k'
        m_rg = eq_const(op_reg, k80)    # 'R'
        m_ct = eq_const(op_reg, k63)    # 'c'

        # 1. Write A[i] := v_b on 'w'
        for ar, ki in zip(arr_regs, k_idx):
            mi = eq_const(a_tok, ki)
            wri = keep(m_wr, mi)
            drop(mi)
            mux_update(ar, v_b, wri)
            drop(wri)

        # 2. Reverse A[0..3] on 'r'
        old0, old1, old2, old3 = (copy(ar) for ar in arr_regs)
        mux_update(arr_regs[0], old3, m_rv)
        mux_update(arr_regs[1], old2, m_rv)
        mux_update(arr_regs[2], old1, m_rv)
        mux_update(arr_regs[3], old0, m_rv)
        for o in (old0, old1, old2, old3):
            drop(o)

        # 3. Shared 5-comparator sorting network on copy S[0..3]
        s_arr = [copy(ar) for ar in arr_regs]
        for i, j in ((0, 1), (2, 3), (0, 2), (1, 3), (1, 2)):
            cas_pair(s_arr, i, j)

        # Commit sorted order to A[0..3] on 's'
        for ar, sr in zip(arr_regs, s_arr):
            mux_update(ar, sr, m_st)

        # 4. Compute order-stat S[a_tok], range '0' + (S[3] - S[0]), get A[a_tok], count(v_a)
        res_rank = read_by_idx(s_arr, a_tok)

        s0_inv = un(s_arr[0], (2, 1, 0))
        s0_neg = mask_low4(add_in_loop(s0_inv, k1, rounds))
        drop(s0_inv)
        span = mask_low4(add_in_loop(s_arr[3], s0_neg, rounds))
        drop(s0_neg)
        res_rng = mask_low4(add_in_loop(span, k48, rounds))
        drop(span)
        for sr in s_arr:
            drop(sr)

        res_get = read_by_idx(arr_regs, a_tok)

        cnt_acc = copy(k48)
        for ar in arr_regs:
            eqi = eq_reg(ar, v_a)
            inc = keep(eqi, k1)
            drop(eqi)
            nc = mask_low4(add_in_loop(cnt_acc, inc, rounds))
            drop(inc)
            drop(cnt_acc)
            cnt_acc = nc

        # 5. Output mux
        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        m_sr = oradd(m_st, m_rv)
        res = keep(v_b, m_wr)
        res = acc_term(res, res_get, m_gt)
        res = acc_term(res, arr_regs[0], m_sr)
        res = acc_term(res, res_rank, m_rk)
        res = acc_term(res, res_rng, m_rg)
        res = acc_term(res, cnt_acc, m_ct)

        for dm in (m_wr, m_gt, m_st, m_rv, m_rk, m_rg, m_ct, m_sr, res_rank, res_rng, res_get, cnt_acc):
            drop(dm)
        sc_eval.keep(res)

    drop(op_reg)
    drop(a_tok)
    drop(v_a)
    drop(v_b)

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

    return LispStats4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "A0": arr_regs[0], "A3": arr_regs[3], "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
