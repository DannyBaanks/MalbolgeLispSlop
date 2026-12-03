"""H74: Re-executable fixed19 4-Cell Circular Tape Machine (Brainfuck-Lisp) VM.

Operates on a 4-cell circular tape ``T[0..3]`` (single ASCII digits ``'0'..'9'``,
initialized to ``'0'``), a movable head pointer ``H`` (``'0'..'3'``), and
``ANS`` (``!``), compiled under StrictAlloc with Zig 0.16 sparse image
materialization (H71).

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS``):

    (> _ _) -> move head right H := (H + 1) % 4, emit T[H]
    (< _ _) -> move head left  H := (H - 1) % 4, emit T[H]
    (+ n _) -> T[H] := T[H] + (n - '0'), emit T[H]
    (- n _) -> T[H] := T[H] - (n - '0'), emit T[H]
    (w x _) -> write T[H] := x, emit T[H]
    (r _ _) -> read T[H], emit T[H]
    (p _ _) -> emit head position '0' + H
    (s _ _) -> swap T[H] <-> T[(H + 1) % 4], emit new T[H]
    (z x _) -> conditional write: if T[H] == '0' then T[H] := x, emit T[H]
    (S _ _) -> emit sum '0' + sum(T[i] - '0')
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

LOWERING = "fixed19-native-lisp-bf4-v1"
INIT_CHAR = ord("0")
TAPE_SIZE = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H74 4-cell circular tape machine VM."""
    tape = [initial] * TAPE_SIZE
    head = 0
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
        if op == ord(">"):
            head = (head + 1) % TAPE_SIZE
            res = tape[head]
        elif op == ord("<"):
            head = (head - 1) % TAPE_SIZE
            res = tape[head]
        elif op == ord("+"):
            tape[head] = (tape[head] + (v1 - 48)) % 81
            res = tape[head]
        elif op == ord("-"):
            tape[head] = (tape[head] - (v1 - 48)) % 81
            res = tape[head]
        elif op == ord("w"):
            tape[head] = v1
            res = tape[head]
        elif op == ord("r"):
            res = tape[head]
        elif op == ord("p"):
            res = 48 + head
        elif op == ord("s"):
            nxt = (head + 1) % TAPE_SIZE
            tape[head], tape[nxt] = tape[nxt], tape[head]
            res = tape[head]
        elif op == ord("z"):
            if tape[head] == ord("0"):
                tape[head] = v1
            res = tape[head]
        elif op == ord("S"):
            res = (48 + sum((c - 48) % 81 for c in tape)) % 81
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispBf4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_bf4(rounds: int = 3, params: dict[str, int] | None = None) -> LispBf4Repl:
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
    k19 = claim_const(19, "k19")  # -62 mod 81 ('>')
    k21 = claim_const(21, "k21")  # -60 mod 81 ('<')
    k30 = claim_const(30, "k30")  # -51 mod 81 ('3')
    k31 = claim_const(31, "k31")  # -50 mod 81 ('2')
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k36 = claim_const(36, "k36")  # -45 mod 81 ('-')
    k38 = claim_const(38, "k38")  # -43 mod 81 ('+')
    k40 = claim_const(40, "k40")  # -122 mod 81 ('z')
    k43 = claim_const(43, "k43")  # -119 mod 81 ('w')
    k47 = claim_const(47, "k47")  # -115 mod 81 ('s')
    k48 = claim_const(48, "k48")  # +'0', -33 ('!'), -114 ('r')
    k49 = claim_const(49, "k49")  # sub offset
    k50 = claim_const(50, "k50")  # -112 mod 81 ('p')
    k51 = claim_const(51, "k51")  # '3'
    k79 = claim_const(79, "k79")  # -83 mod 81 ('S')
    k80 = claim_const(80, "k80")  # -1 mod 81
    k_idx = (k33, k32, k31, k30)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    tape_regs = [reg_pool.pop(0) for _ in range(TAPE_SIZE)]
    head_reg = reg_pool.pop(0)
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(TAPE_SIZE):
        memory.claim(tape_regs[i], INIT_CHAR, f"tape_{i}")
    memory.claim(head_reg, INIT_CHAR, "head_reg")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*tape_regs, head_reg, ans_reg):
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

    def cond_swap(reg_i: RegRef, reg_j: RegRef, swap_mask: RegRef) -> None:
        old_i = copy(reg_i)
        old_j = copy(reg_j)
        mux_update(reg_i, old_j, swap_mask)
        mux_update(reg_j, old_i, swap_mask)
        drop(old_i)
        drop(old_j)

    # Read 7-byte frame `(op a b)` (consume b and ')')
    op_reg = read_into(skip_before=0)
    r1_reg = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    last = put("input", last)
    last = put("input", last)
    put("input", last)

    v1 = resolve_tok(r1_reg)
    drop(r1_reg)

    with sa.scope("bf4_eval") as sc_eval:
        m_right = eq_const(op_reg, k19)  # '>'
        m_left = eq_const(op_reg, k21)   # '<'
        m_plus = eq_const(op_reg, k38)   # '+'
        m_minus = eq_const(op_reg, k36)  # '-'
        m_write = eq_const(op_reg, k43)  # 'w'
        m_read = eq_const(op_reg, k48)   # 'r'
        m_pos = eq_const(op_reg, k50)    # 'p'
        m_swap = eq_const(op_reg, k47)   # 's'
        m_zwr = eq_const(op_reg, k40)    # 'z'
        m_sum = eq_const(op_reg, k79)    # 'S'

        # 1. Head movement (> and <) modulo 4 ('0'..'3')
        h_is3 = eq_const(head_reg, k30)
        h_inc = mask_low4(add_in_loop(head_reg, k1, rounds))
        h_r_nxt = mux_select(h_is3, k48, h_inc)
        drop(h_is3)
        drop(h_inc)
        mux_update(head_reg, h_r_nxt, m_right)
        drop(h_r_nxt)

        h_is0 = eq_const(head_reg, k33)
        h_dec = mask_low4(add_in_loop(head_reg, k80, rounds))
        h_l_nxt = mux_select(h_is0, k51, h_dec)
        drop(h_is0)
        drop(h_dec)
        mux_update(head_reg, h_l_nxt, m_left)
        drop(h_l_nxt)

        # 2. Tape updates at current head: +, -, w, z
        v1_dig = mask_low4(add_in_loop(v1, k33, rounds))
        v1_comp = mask_low4(un(v1, (2, 1, 0)))
        v1_sub = mask_low4(add_in_loop(v1_comp, k49, rounds))
        drop(v1_comp)

        for tr, k_i in zip(tape_regs, k_idx):
            m_at = eq_const(head_reg, k_i)

            # (+)
            wr_p = keep(m_plus, m_at)
            t_p = mask_low4(add_in_loop(tr, v1_dig, rounds))
            mux_update(tr, t_p, wr_p)
            drop(t_p)
            drop(wr_p)

            # (-)
            wr_m = keep(m_minus, m_at)
            t_m = mask_low4(add_in_loop(tr, v1_sub, rounds))
            mux_update(tr, t_m, wr_m)
            drop(t_m)
            drop(wr_m)

            # (w)
            wr_w = keep(m_write, m_at)
            mux_update(tr, v1, wr_w)
            drop(wr_w)

            # (z): write v1 if T[H] == '0'
            t_is0 = eq_const(tr, k33)
            wr_z0 = keep(m_zwr, m_at)
            wr_z = keep(wr_z0, t_is0)
            drop(wr_z0)
            drop(t_is0)
            mux_update(tr, v1, wr_z)
            drop(wr_z)

            drop(m_at)

        drop(v1_dig)
        drop(v1_sub)

        # 3. (s _ _) swap T[H] <-> T[(H + 1) % 4]
        for i in range(TAPE_SIZE):
            m_at = eq_const(head_reg, k_idx[i])
            sw = keep(m_swap, m_at)
            drop(m_at)
            cond_swap(tape_regs[i], tape_regs[(i + 1) % TAPE_SIZE], sw)
            drop(sw)

        # 4. Read T[H]
        cur_cell = uniform(0)
        for tr, k_i in zip(tape_regs, k_idx):
            m_at = eq_const(head_reg, k_i)
            part = keep(tr, m_at)
            drop(m_at)
            nxt = oradd(cur_cell, part)
            drop(cur_cell)
            drop(part)
            cur_cell = nxt

        # 5. (S _ _) sum of all 4 tape cells
        sum_acc = copy(tape_regs[0])
        for tr in tape_regs[1:]:
            di = mask_low4(add_in_loop(tr, k33, rounds))
            nxt_s = mask_low4(add_in_loop(sum_acc, di, rounds))
            drop(di)
            drop(sum_acc)
            sum_acc = nxt_s

        # Output: p -> head_reg, S -> sum_acc, all other valid ops -> cur_cell
        m_cell_1 = oradd(m_right, m_left)
        m_cell_2 = oradd(m_plus, m_minus)
        m_cell_3 = oradd(m_write, m_read)
        m_cell_4 = oradd(m_swap, m_zwr)
        m_c12 = oradd(m_cell_1, m_cell_2)
        m_c34 = oradd(m_cell_3, m_cell_4)
        m_cell = oradd(m_c12, m_c34)
        for dm in (
            m_right, m_left, m_plus, m_minus, m_write, m_read, m_swap, m_zwr,
            m_cell_1, m_cell_2, m_cell_3, m_cell_4, m_c12, m_c34,
        ):
            drop(dm)

        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        res = keep(cur_cell, m_cell)
        drop(cur_cell)
        drop(m_cell)
        res = acc_term(res, head_reg, m_pos)
        drop(m_pos)
        res = acc_term(res, sum_acc, m_sum)
        drop(sum_acc)
        drop(m_sum)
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

    return LispBf4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "T0": tape_regs[0], "H": head_reg, "C2": c2, "M80": m80, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
