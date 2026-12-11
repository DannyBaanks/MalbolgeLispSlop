"""H103: Re-executable fixed19 4-Slot LFU (Least Frequently Used) Cache Mini-Lisp VM.

Maintains a 4-entry LFU cache ``(K[0..3], V[0..3], FREQ[0..3])`` in MRU-to-LRU
slot order (slot 0 = most recently accessed, slot 3 = least recently accessed,
``FREQ[i] in 0..9`` where ``0`` marks empty) plus ``ANS`` (``!``) in native
fixed19 cells with branchless frequency tracking, lowest-frequency + LRU
tie-break eviction, explicit evict, frequency query, count, and clear,
compiled under StrictAlloc with Zig 0.16 sparse image materialization (H71).

7-byte frames ``(op k v)`` (``!`` resolves to ``ANS`` on operand ``v``):

    (p k v) -> put (k, v): hit increments freq (cap 9) & promotes to slot 0;
               miss evicts min-freq (LRU tie-break) slot and inserts with freq=1; emit v
    (g k _) -> get k: hit increments freq (cap 9), promotes to slot 0 & emits V[k]; else '0'
    (f k _) -> freq of k: emit '0' + FREQ[k] ('1'..'9' if present, '0' if absent)
    (e k _) -> evict k: remove k if present and compact left; emit '1' if removed else '0'
    (c _ _) -> count active entries ('0'..'4')
    (x _ _) -> clear all 4 entries; emit '0'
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

LOWERING = "fixed19-native-lisp-lfu4-v1"
INIT_CHAR = ord("0")
CAP = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H103 4-slot LFU cache VM."""
    # Stored in MRU-to-LRU order: list of [key, val, freq]
    entries: list[list[int]] = []
    ans = initial
    out = bytearray()
    idx = 0
    while idx < len(stdin):
        if stdin[idx] == 0:
            break
        if idx + 7 > len(stdin):
            break
        op = stdin[idx + 1]
        k_tok = stdin[idx + 3] % 81
        v_raw = stdin[idx + 5]
        v_val = ans if v_raw == ord("!") else (v_raw % 81)

        hit = next((i for i, e in enumerate(entries) if e[0] == k_tok), -1)
        if op == ord("p"):
            if hit >= 0:
                new_f = min(9, entries[hit][2] + 1)
                entries.pop(hit)
                entries.insert(0, [k_tok, v_val, new_f])
            else:
                if len(entries) == CAP:
                    min_f = min(e[2] for e in entries)
                    # Evict LRU among minimum-frequency entries (largest index)
                    victim = max(i for i, e in enumerate(entries) if e[2] == min_f)
                    entries.pop(victim)
                entries.insert(0, [k_tok, v_val, 1])
            res = v_val
        elif op == ord("g"):
            if hit >= 0:
                e = entries.pop(hit)
                e[2] = min(9, e[2] + 1)
                entries.insert(0, e)
                res = e[1]
            else:
                res = initial
        elif op == ord("f"):
            res = (48 + entries[hit][2]) if hit >= 0 else initial
        elif op == ord("e"):
            if hit >= 0:
                entries.pop(hit)
                res = ord("1")
            else:
                res = ord("0")
        elif op == ord("c"):
            res = 48 + len(entries)
        elif op == ord("x"):
            entries.clear()
            res = initial
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispLfu4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_lfu4(rounds: int = 3, params: dict[str, int] | None = None) -> LispLfu4Repl:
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
    k42 = claim_const(42, "k42")  # -120 mod 81 ('x')
    k48 = claim_const(48, "k48")  # '0', -33 ('!')
    k49 = claim_const(49, "k49")  # '1'
    k50 = claim_const(50, "k50")  # -112 mod 81 ('p')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k60 = claim_const(60, "k60")  # -102 mod 81 ('f')
    k61 = claim_const(61, "k61")  # -101 mod 81 ('e')
    k63 = claim_const(63, "k63")  # -99 mod 81 ('c')
    k72 = claim_const(72, "k72")  # -9 mod 81
    k80 = claim_const(80, "k80")  # -1 mod 81

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    k_regs = [reg_pool.pop(0) for _ in range(CAP)]
    v_regs = [reg_pool.pop(0) for _ in range(CAP)]
    f_regs = [reg_pool.pop(0) for _ in range(CAP)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(CAP):
        memory.claim(k_regs[i], INIT_CHAR, f"k_{i}")
        memory.claim(v_regs[i], INIT_CHAR, f"v_{i}")
        memory.claim(f_regs[i], 0, f"f_{i}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*k_regs, *v_regs, *f_regs, ans_reg):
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

    def or_bool(x: RegRef, y_r: RegRef) -> RegRef:
        s = oradd(x, y_r)
        return mask_low4(unary_ip(s, (0, 1, 1)))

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

    def lt_small(a: RegRef, b: RegRef) -> RegRef:
        """Exact a < b for a, b in 0..9."""
        comp_b = mask_low4(un(b, (2, 1, 0)))
        neg_b = mask_low4(add_in_loop(comp_b, k1, rounds))
        drop(comp_b)
        diff = mask_low4(add_in_loop(a, neg_b, rounds))
        drop(neg_b)
        lt_m = broadcast_t3_is2(diff)
        drop(diff)
        return lt_m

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

    # Read 7-byte frame `(op k v)`
    op_reg = read_into(skip_before=0)
    k_tok = read_into(skip_before=1)
    v_tok = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)  # ')'

    v_val = resolve_tok(v_tok)
    drop(v_tok)

    with sa.scope("lfu4_eval") as sc_eval:
        def acc_res(val_r: RegRef, mask_r: RegRef) -> None:
            nonlocal res
            term = keep(val_r, mask_r)
            nxt = oradd(res, term)
            drop(res)
            drop(term)
            res = nxt

        res = uniform(0)

        # 1. Scan all 4 slots for key match (active iff FREQ[i] != 0)
        hits: list[RegRef] = []
        any_hit = uniform(0)
        found_val = uniform(0)
        found_freq = uniform(0)
        for i in range(CAP):
            fz = is_zero4(f_regs[i])
            is_u = mask_low4(un(fz, (1, 0, 0)))
            drop(fz)
            eq_k = eq_reg(k_regs[i], k_tok)
            hi = keep(is_u, eq_k)
            drop(is_u)
            drop(eq_k)
            hits.append(hi)

            nxt_ah = or_bool(any_hit, hi)
            drop(any_hit)
            any_hit = nxt_ah

            pv = keep(v_regs[i], hi)
            nxt_fv = oradd(found_val, pv)
            drop(found_val)
            drop(pv)
            found_val = nxt_fv

            pf = keep(f_regs[i], hi)
            nxt_ff = oradd(found_freq, pf)
            drop(found_freq)
            drop(pf)
            found_freq = nxt_ff

        # Emit outputs for put, get, freq, evict
        m_put = eq_const(op_reg, k50)  # 'p'
        acc_res(v_val, m_put)

        m_get = eq_const(op_reg, k59)  # 'g'
        res_get = mux_select(any_hit, found_val, k48)
        acc_res(res_get, m_get)
        drop(res_get)

        m_frq = eq_const(op_reg, k60)  # 'f'
        freq_ch = mask_low4(add_in_loop(found_freq, k48, rounds))
        res_frq = mux_select(any_hit, freq_ch, k48)
        drop(freq_ch)
        acc_res(res_frq, m_frq)
        drop(res_frq)
        drop(m_frq)

        m_evc = eq_const(op_reg, k61)  # 'e'
        res_evc = mux_select(any_hit, k49, k48)
        acc_res(res_evc, m_evc)
        drop(res_evc)

        # Compute victim slot on miss (lowest FREQ[i], tie-break largest index = LRU)
        # Scan i = 3, 2, 1, 0; update only if FREQ[i] < min_f
        min_f = copy(f_regs[3])
        vic_m = [uniform(0), uniform(0), uniform(0), uniform(1)]
        for i in (2, 1, 0):
            is_lt = lt_small(f_regs[i], min_f)
            nxt_mf = mux_select(is_lt, f_regs[i], min_f)
            drop(min_f)
            min_f = nxt_mf
            not_lt = mask_low4(un(is_lt, (1, 0, 0)))
            for j in range(CAP):
                if j == i:
                    nv = copy(is_lt)
                else:
                    nv = keep(vic_m[j], not_lt)
                drop(vic_m[j])
                vic_m[j] = nv
            drop(is_lt)
            drop(not_lt)
        drop(min_f)

        # Unified promote/insert target mask `targ[i]`:
        # on hit (put or get): hits[i]; on put-miss: vic_m[i]
        get_hit = keep(m_get, any_hit)
        do_promote = or_bool(m_put, get_hit)
        drop(get_hit)
        drop(m_get)
        not_hit = mask_low4(un(any_hit, (1, 0, 0)))
        put_miss = keep(m_put, not_hit)
        drop(not_hit)

        targ = []
        for i in range(CAP):
            th = keep(hits[i], any_hit)
            tm = keep(vic_m[i], put_miss)
            ti = or_bool(th, tm)
            drop(th)
            drop(tm)
            drop(vic_m[i])
            targ.append(ti)
        drop(put_miss)

        # New slot-0 entry on do_promote: (k_tok, new_v0, new_f0)
        new_v0 = mux_select(m_put, v_val, found_val)
        drop(m_put)
        drop(found_val)

        # new_f0 = min(9, found_freq + 1) if any_hit else 1
        eq_9 = eq_const(found_freq, k72)
        inc_f = mask_low4(add_in_loop(found_freq, k1, rounds))
        drop(found_freq)
        dec_f = mask_low4(add_in_loop(inc_f, k80, rounds))
        hit_f = mux_select(eq_9, dec_f, inc_f)
        drop(eq_9)
        drop(inc_f)
        drop(dec_f)
        new_f0 = mux_select(any_hit, hit_f, k1)
        drop(hit_f)

        # Promote shift: targ_below[i] = OR_{j < i} targ[j] for i = 1..3
        # Slot i shifts right from i-1 iff do_promote && !targ_below[i]
        tb1 = copy(targ[0])
        tb2 = or_bool(tb1, targ[1])
        tb3 = or_bool(tb2, targ[2])
        for ti in targ:
            drop(ti)

        for i, tb in ((3, tb3), (2, tb2), (1, tb1)):
            not_tb = mask_low4(un(tb, (1, 0, 0)))
            drop(tb)
            sh_r = keep(do_promote, not_tb)
            drop(not_tb)
            mux_update(k_regs[i], k_regs[i - 1], sh_r)
            mux_update(v_regs[i], v_regs[i - 1], sh_r)
            mux_update(f_regs[i], f_regs[i - 1], sh_r)
            drop(sh_r)

        mux_update(k_regs[0], k_tok, do_promote)
        mux_update(v_regs[0], new_v0, do_promote)
        mux_update(f_regs[0], new_f0, do_promote)
        drop(do_promote)
        drop(new_v0)
        drop(new_f0)

        # Evict (e): on (m_evc && any_hit), compact slots >= hit left
        do_evc = keep(m_evc, any_hit)
        drop(m_evc)
        drop(any_hit)
        at_or_after = [copy(hits[0])]
        for i in range(1, CAP):
            at_or_after.append(or_bool(at_or_after[-1], hits[i]))
        for hi in hits:
            drop(hi)

        z0 = uniform(0)
        for i in range(CAP):
            ev_i = keep(do_evc, at_or_after[i])
            if i < CAP - 1:
                mux_update(k_regs[i], k_regs[i + 1], ev_i)
                mux_update(v_regs[i], v_regs[i + 1], ev_i)
                mux_update(f_regs[i], f_regs[i + 1], ev_i)
            else:
                mux_update(k_regs[i], k48, ev_i)
                mux_update(v_regs[i], k48, ev_i)
                mux_update(f_regs[i], z0, ev_i)
            drop(ev_i)
        drop(do_evc)
        for ao in at_or_after:
            drop(ao)

        # Clear (x): reset all slots
        m_clr = eq_const(op_reg, k42)  # 'x'
        acc_res(k48, m_clr)
        for i in range(CAP):
            mux_update(k_regs[i], k48, m_clr)
            mux_update(v_regs[i], k48, m_clr)
            mux_update(f_regs[i], z0, m_clr)
        drop(z0)
        drop(m_clr)

        # Count (c): count slots with FREQ[i] != 0
        m_cnt = eq_const(op_reg, k63)  # 'c'
        cnt_acc = copy(k48)
        for fr in f_regs:
            fz = is_zero4(fr)
            nz = mask_low4(un(fz, (1, 0, 0)))
            drop(fz)
            inc = keep(k1, nz)
            drop(nz)
            nc = mask_low4(add_in_loop(cnt_acc, inc, rounds))
            drop(inc)
            drop(cnt_acc)
            cnt_acc = nc
        acc_res(cnt_acc, m_cnt)
        drop(cnt_acc)
        drop(m_cnt)

        sc_eval.keep(res)

    drop(op_reg)
    drop(k_tok)
    drop(v_val)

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

    return LispLfu4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "K0": k_regs[0], "F0": f_regs[0], "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
