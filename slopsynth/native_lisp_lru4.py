"""H93: Re-executable fixed19 4-Slot LRU (Least Recently Used) Cache Mini-Lisp VM.

Maintains a 4-entry LRU cache ``(K[0..3], V[0..3], USED[0..3])`` in exact
MRU-to-LRU order (slot 0 = MRU, slot 3 = LRU) plus ``ANS`` (``!``) in native
fixed19 cells with branchless hit-promotion, tail-eviction, MRU/LRU peek,
membership, count, and clear, compiled under StrictAlloc with Zig 0.16 sparse
image materialization (H71).

7-byte frames ``(op k v)`` (``!`` resolves to ``ANS`` on operand ``v``):

    (p k v) -> put: promote k to MRU with value v (evicting LRU if full & miss); emit v
    (g k _) -> get: if k in cache, promote k to MRU and emit V[k]; else emit '0'
    (h k _) -> has-key: emit '1' if k in cache else '0' (no recency change)
    (m _ _) -> peek MRU value (slot 0 if non-empty else '0')
    (l _ _) -> peek LRU value (last active slot if non-empty else '0')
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

LOWERING = "fixed19-native-lisp-lru4-v1"
INIT_CHAR = ord("0")
CAP = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H93 4-slot LRU cache VM."""
    entries: list[tuple[int, int]] = []  # index 0 = MRU, index -1 = LRU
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

        hit = next((i for i, (ek, _ev) in enumerate(entries) if ek == k_tok), -1)
        if op == ord("p"):
            if hit >= 0:
                entries.pop(hit)
            elif len(entries) >= CAP:
                entries.pop()
            entries.insert(0, (k_tok, v_val))
            res = v_val
        elif op == ord("g"):
            if hit >= 0:
                ek, ev = entries.pop(hit)
                entries.insert(0, (ek, ev))
                res = ev
            else:
                res = initial
        elif op == ord("h"):
            res = ord("1") if hit >= 0 else ord("0")
        elif op == ord("m"):
            res = entries[0][1] if entries else initial
        elif op == ord("l"):
            res = entries[-1][1] if entries else initial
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
class LispLru4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_lru4(rounds: int = 3, params: dict[str, int] | None = None) -> LispLru4Repl:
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
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k42 = claim_const(42, "k42")  # -120 mod 81 ('x')
    k48 = claim_const(48, "k48")  # '0', -33 ('!')
    k49 = claim_const(49, "k49")  # '1'
    k50 = claim_const(50, "k50")  # -112 mod 81 ('p')
    k53 = claim_const(53, "k53")  # -109 mod 81 ('m')
    k54 = claim_const(54, "k54")  # -108 mod 81 ('l')
    k58 = claim_const(58, "k58")  # -104 mod 81 ('h')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k63 = claim_const(63, "k63")  # -99 mod 81 ('c')

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    k_regs = [reg_pool.pop(0) for _ in range(CAP)]
    v_regs = [reg_pool.pop(0) for _ in range(CAP)]
    u_regs = [reg_pool.pop(0) for _ in range(CAP)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(CAP):
        memory.claim(k_regs[i], INIT_CHAR, f"k_{i}")
        memory.claim(v_regs[i], INIT_CHAR, f"v_{i}")
        memory.claim(u_regs[i], INIT_CHAR, f"u_{i}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*k_regs, *v_regs, *u_regs, ans_reg):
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

    def or_bool(a: RegRef, b: RegRef) -> RegRef:
        raw = oradd(a, b)
        out = mask_low4(un(raw, (0, 1, 1)))
        drop(raw)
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

    # Read 7-byte frame `(op k v)`
    op_reg = read_into(skip_before=0)
    k_tok = read_into(skip_before=1)
    v_tok = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)  # ')'

    v_val = resolve_tok(v_tok)
    drop(v_tok)

    with sa.scope("lru4_eval") as sc_eval:
        m_put = eq_const(op_reg, k50)   # 'p'
        m_get = eq_const(op_reg, k59)   # 'g'
        m_has = eq_const(op_reg, k58)   # 'h'
        m_mru = eq_const(op_reg, k53)   # 'm'
        m_lru = eq_const(op_reg, k54)   # 'l'
        m_cnt = eq_const(op_reg, k63)   # 'c'
        m_clr = eq_const(op_reg, k42)   # 'x'

        # 1. Scan all 4 slots for key hit
        hits: list[RegRef] = []
        any_hit = uniform(0)
        found_val = uniform(0)
        for i in range(CAP):
            is_u = eq_const(u_regs[i], k32)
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

        res_get = mux_select(any_hit, found_val, k48)
        res_has = mux_select(any_hit, k49, k48)

        # 2. Promote-or-insert (on put, or on get-hit)
        get_hit = keep(m_get, any_hit)
        do_move = or_bool(m_put, get_hit)
        drop(get_hit)
        drop(any_hit)

        new_v0 = mux_select(m_put, v_val, found_val)
        drop(found_val)

        # hit_below[i] = OR_{j < i} hits[j] for i = 1, 2, 3
        hb1 = copy(hits[0])
        hb2 = or_bool(hb1, hits[1])
        hb3 = or_bool(hb2, hits[2])
        for hi in hits:
            drop(hi)

        # Shift slots 3, 2, 1 right in reverse order when do_move && !hit_below[i]
        for i, hb in ((3, hb3), (2, hb2), (1, hb1)):
            not_hb = mask_low4(un(hb, (1, 0, 0)))
            drop(hb)
            sh = keep(do_move, not_hb)
            drop(not_hb)
            mux_update(k_regs[i], k_regs[i - 1], sh)
            mux_update(v_regs[i], v_regs[i - 1], sh)
            mux_update(u_regs[i], u_regs[i - 1], sh)
            drop(sh)

        # Write MRU slot 0
        mux_update(k_regs[0], k_tok, do_move)
        mux_update(v_regs[0], new_v0, do_move)
        mux_update(u_regs[0], k49, do_move)
        drop(do_move)
        drop(new_v0)

        # Clear all slots on 'x'
        for i in range(CAP):
            mux_update(k_regs[i], k48, m_clr)
            mux_update(v_regs[i], k48, m_clr)
            mux_update(u_regs[i], k48, m_clr)

        # 3. Peek MRU (slot 0) and LRU (last active slot), plus count
        u0_used = eq_const(u_regs[0], k32)
        res_mru = mux_select(u0_used, v_regs[0], k48)
        drop(u0_used)

        res_lru = copy(k48)
        for i in range(CAP):
            ui_used = eq_const(u_regs[i], k32)
            nxt_lru = mux_select(ui_used, v_regs[i], res_lru)
            drop(ui_used)
            drop(res_lru)
            res_lru = nxt_lru

        cnt_acc = copy(u_regs[0])
        for ur in u_regs[1:]:
            di = mask_low4(add_in_loop(ur, k33, rounds))
            nc = mask_low4(add_in_loop(cnt_acc, di, rounds))
            drop(di)
            drop(cnt_acc)
            cnt_acc = nc

        # 4. Output mux
        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        res = keep(v_val, m_put)
        res = acc_term(res, res_get, m_get)
        res = acc_term(res, res_has, m_has)
        res = acc_term(res, res_mru, m_mru)
        res = acc_term(res, res_lru, m_lru)
        res = acc_term(res, cnt_acc, m_cnt)
        res = acc_term(res, k48, m_clr)

        for dm in (
            m_put, m_get, m_has, m_mru, m_lru, m_cnt, m_clr,
            res_get, res_has, res_mru, res_lru, cnt_acc,
        ):
            drop(dm)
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

    return LispLru4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "K0": k_regs[0], "V0": v_regs[0], "U0": u_regs[0], "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
