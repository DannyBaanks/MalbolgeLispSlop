"""H77: Re-executable fixed19 4-Register RISC / ALU & Conditional-Move Mini-Lisp VM.

Operates on 4 general-purpose registers ``R[0..3]`` (single ASCII digits
``'0'..'9'`` / values mod 81, initialized to ``'0'``), a 1-bit predicate flag
``Z`` (``'0'`` or ``'1'``, initialized to ``'0'``), and ``ANS`` (``!``),
compiled under StrictAlloc with Zig 0.16 sparse image materialization (H71).

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS`` on operand ``b``):

    (l r v) -> load immediate: R[r] := v, Z := (v == '0'), emit R[r]
    (m d s) -> move: R[d] := R[s], Z := (R[d] == '0'), emit R[d]
    (+ d s) -> add digit: R[d] := (R[d] + (R[s] - '0')) % 81, Z := (R[d] == '0'), emit R[d]
    (- d s) -> sub digit: R[d] := (R[d] - (R[s] - '0')) % 81, Z := (R[d] == '0'), emit R[d]
    (w a b) -> swap: R[a] <-> R[b], emit new R[a]
    (e a b) -> compare equal: Z := ('1' if R[a] == R[b] else '0'), emit Z
    (c d s) -> cmoveq: if Z == '1' then R[d] := R[s], emit R[d]
    (n d s) -> cmovne: if Z == '0' then R[d] := R[s], emit R[d]
    (g r _) -> get register: emit R[r]
    (f _ _) -> read flag: emit Z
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

LOWERING = "fixed19-native-lisp-risc4-v1"
INIT_CHAR = ord("0")
NUM_REGS = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H77 4-register RISC Mini-Lisp VM."""
    regs = [initial] * NUM_REGS
    zflag = ord("0")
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
        v_b = ans if b_tok == ord("!") else b_tok
        ia = a_tok - 48
        ib = b_tok - 48
        if op == ord("l") and 0 <= ia < NUM_REGS:
            regs[ia] = v_b % 81
            zflag = ord("1") if regs[ia] == ord("0") else ord("0")
            res = regs[ia]
        elif op == ord("m") and 0 <= ia < NUM_REGS and 0 <= ib < NUM_REGS:
            regs[ia] = regs[ib]
            zflag = ord("1") if regs[ia] == ord("0") else ord("0")
            res = regs[ia]
        elif op == ord("+") and 0 <= ia < NUM_REGS and 0 <= ib < NUM_REGS:
            regs[ia] = (regs[ia] + (regs[ib] - 48)) % 81
            zflag = ord("1") if regs[ia] == ord("0") else ord("0")
            res = regs[ia]
        elif op == ord("-") and 0 <= ia < NUM_REGS and 0 <= ib < NUM_REGS:
            regs[ia] = (regs[ia] - (regs[ib] - 48)) % 81
            zflag = ord("1") if regs[ia] == ord("0") else ord("0")
            res = regs[ia]
        elif op == ord("w") and 0 <= ia < NUM_REGS and 0 <= ib < NUM_REGS:
            regs[ia], regs[ib] = regs[ib], regs[ia]
            res = regs[ia]
        elif op == ord("e") and 0 <= ia < NUM_REGS and 0 <= ib < NUM_REGS:
            zflag = ord("1") if regs[ia] == regs[ib] else ord("0")
            res = zflag
        elif op == ord("c") and 0 <= ia < NUM_REGS and 0 <= ib < NUM_REGS:
            if zflag == ord("1"):
                regs[ia] = regs[ib]
            res = regs[ia]
        elif op == ord("n") and 0 <= ia < NUM_REGS and 0 <= ib < NUM_REGS:
            if zflag == ord("0"):
                regs[ia] = regs[ib]
            res = regs[ia]
        elif op == ord("g") and 0 <= ia < NUM_REGS:
            res = regs[ia]
        elif op == ord("f"):
            res = zflag
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispRisc4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_risc4(rounds: int = 3, params: dict[str, int] | None = None) -> LispRisc4Repl:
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
    k30 = claim_const(30, "k30")  # -51 mod 81 ('3')
    k31 = claim_const(31, "k31")  # -50 mod 81 ('2')
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k36 = claim_const(36, "k36")  # -45 mod 81 ('-')
    k38 = claim_const(38, "k38")  # -43 mod 81 ('+')
    k43 = claim_const(43, "k43")  # -119 mod 81 ('w')
    k48 = claim_const(48, "k48")  # '0', -33 ('!')
    k49 = claim_const(49, "k49")  # '1', sub offset
    k52 = claim_const(52, "k52")  # -110 mod 81 ('n')
    k53 = claim_const(53, "k53")  # -109 mod 81 ('m')
    k54 = claim_const(54, "k54")  # -108 mod 81 ('l')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k60 = claim_const(60, "k60")  # -102 mod 81 ('f')
    k61 = claim_const(61, "k61")  # -101 mod 81 ('e')
    k63 = claim_const(63, "k63")  # -99 mod 81 ('c')
    k_idx = (k33, k32, k31, k30)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    gp_regs = [reg_pool.pop(0) for _ in range(NUM_REGS)]
    z_reg = reg_pool.pop(0)
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(NUM_REGS):
        memory.claim(gp_regs[i], INIT_CHAR, f"r{i}")
    memory.claim(z_reg, INIT_CHAR, "z_flag")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*gp_regs, z_reg, ans_reg):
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

    def read_reg_by_idx(idx_tok: RegRef) -> RegRef:
        acc = uniform(0)
        for gr, ki in zip(gp_regs, k_idx):
            m_i = eq_const(idx_tok, ki)
            part = keep(gr, m_i)
            drop(m_i)
            nxt = oradd(acc, part)
            drop(acc)
            drop(part)
            acc = nxt
        return acc

    # Read 7-byte frame `(op a b)`
    op_reg = read_into(skip_before=0)
    a_tok = read_into(skip_before=1)
    b_tok = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)  # ')'

    v_b = resolve_tok(b_tok)
    val_a = read_reg_by_idx(a_tok)
    val_b = read_reg_by_idx(b_tok)

    with sa.scope("risc4_eval") as sc_eval:
        m_load = eq_const(op_reg, k54)   # 'l'
        m_mov = eq_const(op_reg, k53)    # 'm'
        m_add = eq_const(op_reg, k38)    # '+'
        m_sub = eq_const(op_reg, k36)    # '-'
        m_swap = eq_const(op_reg, k43)   # 'w'
        m_eq = eq_const(op_reg, k61)     # 'e'
        m_cmov = eq_const(op_reg, k63)   # 'c'
        m_ncmov = eq_const(op_reg, k52)  # 'n'
        m_get = eq_const(op_reg, k59)    # 'g'
        m_flg = eq_const(op_reg, k60)    # 'f'

        # Compute ALU candidate values for R[a]
        vb_dig = mask_low4(add_in_loop(val_b, k33, rounds))
        add_res = mask_low4(add_in_loop(val_a, vb_dig, rounds))
        drop(vb_dig)

        vb_comp = mask_low4(un(val_b, (2, 1, 0)))
        vb_sub = mask_low4(add_in_loop(vb_comp, k49, rounds))
        drop(vb_comp)
        sub_res = mask_low4(add_in_loop(val_a, vb_sub, rounds))
        drop(vb_sub)

        # Conditional move masks based on current z_reg
        z_is1 = eq_const(z_reg, k32)
        z_is0 = eq_const(z_reg, k33)
        do_cmov = keep(m_cmov, z_is1)
        do_ncmov = keep(m_ncmov, z_is0)
        drop(z_is1)
        drop(z_is0)

        # Write-to-R[a] source selection
        m_from_vb_1 = oradd(m_mov, m_swap)
        m_from_vb_2 = oradd(do_cmov, do_ncmov)
        m_from_vb = oradd(m_from_vb_1, m_from_vb_2)
        drop(m_from_vb_1)
        drop(m_from_vb_2)
        drop(do_cmov)
        drop(do_ncmov)

        # New value for R[a] across l, m/w/c/n, +, -
        new_a = keep(v_b, m_load)
        p_vb = keep(val_b, m_from_vb)
        nxt = oradd(new_a, p_vb)
        drop(new_a)
        drop(p_vb)
        new_a = nxt
        p_add = keep(add_res, m_add)
        nxt = oradd(new_a, p_add)
        drop(new_a)
        drop(p_add)
        new_a = nxt
        p_sub = keep(sub_res, m_sub)
        nxt = oradd(new_a, p_sub)
        drop(new_a)
        drop(p_sub)
        new_a = nxt
        drop(add_res)
        drop(sub_res)

        m_wr_a_1 = oradd(m_load, m_from_vb)
        m_wr_a_2 = oradd(m_add, m_sub)
        m_wr_a = oradd(m_wr_a_1, m_wr_a_2)
        drop(m_wr_a_1)
        drop(m_wr_a_2)
        drop(m_from_vb)

        # Update R[a] and (for swap) R[b] := old val_a
        for gr, ki in zip(gp_regs, k_idx):
            ma = eq_const(a_tok, ki)
            wra = keep(m_wr_a, ma)
            drop(ma)
            mux_update(gr, new_a, wra)
            drop(wra)

            mb = eq_const(b_tok, ki)
            wrb = keep(m_swap, mb)
            drop(mb)
            mux_update(gr, val_a, wrb)
            drop(wrb)

        # Update Z flag:
        #   - l, m, +, -: Z := '1' if new_a == '0' else '0'
        #   - e: Z := '1' if val_a == val_b else '0'
        m_alu_1 = oradd(m_load, m_mov)
        m_alu_2 = oradd(m_add, m_sub)
        m_alu = oradd(m_alu_1, m_alu_2)
        drop(m_alu_1)
        drop(m_alu_2)

        na_is0 = eq_const(new_a, k33)
        z_alu = mux_select(na_is0, k49, k48)
        drop(na_is0)
        mux_update(z_reg, z_alu, m_alu)
        drop(z_alu)

        ab_eq = eq_reg(val_a, val_b)
        z_cmp = mux_select(ab_eq, k49, k48)
        drop(ab_eq)
        mux_update(z_reg, z_cmp, m_eq)
        drop(z_cmp)

        # Read final R[a] for output
        final_a = read_reg_by_idx(a_tok)
        m_out_a_1 = oradd(m_alu, m_swap)
        m_out_a_2 = oradd(m_cmov, m_ncmov)
        m_out_a_3 = oradd(m_out_a_1, m_out_a_2)
        m_out_a = oradd(m_out_a_3, m_get)
        m_out_z = oradd(m_eq, m_flg)

        for dm in (
            m_load, m_mov, m_add, m_sub, m_swap, m_eq, m_cmov, m_ncmov, m_get, m_flg,
            m_wr_a, m_alu, m_out_a_1, m_out_a_2, m_out_a_3, new_a,
        ):
            drop(dm)

        res_a = keep(final_a, m_out_a)
        res_z = keep(z_reg, m_out_z)
        drop(final_a)
        drop(m_out_a)
        drop(m_out_z)
        res = oradd(res_a, res_z)
        drop(res_a)
        drop(res_z)
        sc_eval.keep(res)

    drop(op_reg)
    drop(a_tok)
    drop(b_tok)
    drop(v_b)
    drop(val_a)
    drop(val_b)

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

    return LispRisc4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "R0": gp_regs[0], "Z": z_reg, "C2": c2, "M80": m80, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
