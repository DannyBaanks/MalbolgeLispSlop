"""H98: Re-executable fixed19 4-Node Disjoint-Set Union (Union-Find) Graph Connectivity VM.

Maintains a 4-node (``0..3``) eager-flattened disjoint-set forest ``P[0..3]``
(where every root satisfies ``P[r] == r``) plus ``ANS`` (``!``) in native
fixed19 cells with branchless union, find, connectivity query, component size,
component count, and reset, compiled under StrictAlloc with Zig 0.16 sparse
image materialization (H71).

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS`` on ``a`` and ``b``):

    (u a b) -> union(a, b): merge component of b into component of a; emit '1' if merged else '0'
    (f a _) -> find(a): emit canonical component root P[a] ('0'..'3')
    (q a b) -> connected(a, b): emit '1' if P[a] == P[b] else '0'
    (s a _) -> size(a): emit size of node a's component ('1'..'4')
    (c _ _) -> components: emit number of distinct connected components ('1'..'4')
    (x _ _) -> reset P[i] = '0' + i; emit '4'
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

LOWERING = "fixed19-native-lisp-dsu4-v1"
INIT_CHAR = ord("0")
CAP = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H98 4-node Disjoint-Set Union (Union-Find) VM."""
    parent = [48 + i for i in range(CAP)]
    ans = initial
    out = bytearray()
    idx = 0
    while idx < len(stdin):
        if stdin[idx] == 0:
            break
        if idx + 7 > len(stdin):
            break
        op = stdin[idx + 1]
        a_raw = stdin[idx + 3]
        b_raw = stdin[idx + 5]
        a_val = ans if a_raw == ord("!") else (a_raw % 81)
        b_val = ans if b_raw == ord("!") else (b_raw % 81)

        ai = a_val - 48 if 48 <= a_val < 48 + CAP else 0
        bi = b_val - 48 if 48 <= b_val < 48 + CAP else 0
        ra = parent[ai]
        rb = parent[bi]

        if op == ord("u"):
            if ra != rb:
                for i in range(CAP):
                    if parent[i] == rb:
                        parent[i] = ra
                res = ord("1")
            else:
                res = ord("0")
        elif op == ord("f"):
            res = ra
        elif op == ord("q"):
            res = ord("1") if ra == rb else ord("0")
        elif op == ord("s"):
            res = 48 + sum(1 for i in range(CAP) if parent[i] == ra)
        elif op == ord("c"):
            res = 48 + sum(1 for i in range(CAP) if parent[i] == 48 + i)
        elif op == ord("x"):
            parent = [48 + i for i in range(CAP)]
            res = ord("4")
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispDsu4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_dsu4(rounds: int = 3, params: dict[str, int] | None = None) -> LispDsu4Repl:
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
    k42 = claim_const(42, "k42")  # -120 mod 81 ('x')
    k45 = claim_const(45, "k45")  # -117 mod 81 ('u')
    k47 = claim_const(47, "k47")  # -115 mod 81 ('s')
    k48 = claim_const(48, "k48")  # '0', -33 ('!')
    k49 = claim_const(49, "k49")  # '1', -113 ('q')
    k50 = claim_const(50, "k50")  # '2'
    k51 = claim_const(51, "k51")  # '3'
    k52 = claim_const(52, "k52")  # '4'
    k60 = claim_const(60, "k60")  # -102 mod 81 ('f')
    k63 = claim_const(63, "k63")  # -99 mod 81 ('c')
    k_node_neg = (k33, k32, k31, k30)
    k_node_ch = (k48, k49, k50, k51)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    p_regs = [reg_pool.pop(0) for _ in range(CAP)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(CAP):
        memory.claim(p_regs[i], 48 + i, f"p_{i}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*p_regs, ans_reg):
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

    def lookup_parent(idx_r: RegRef) -> RegRef:
        val = copy(p_regs[0])
        for i in range(1, CAP):
            mi = eq_const(idx_r, k_node_neg[i])
            nxt = mux_select(mi, p_regs[i], val)
            drop(mi)
            drop(val)
            val = nxt
        return val

    # Read 7-byte frame `(op a b)`
    op_reg = read_into(skip_before=0)
    a_tok = read_into(skip_before=1)
    b_tok = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)  # ')'

    a_val = resolve_tok(a_tok)
    drop(a_tok)
    b_val = resolve_tok(b_tok)
    drop(b_tok)

    with sa.scope("dsu4_eval") as sc_eval:
        m_uni = eq_const(op_reg, k45)  # 'u'
        m_fnd = eq_const(op_reg, k60)  # 'f'
        m_qry = eq_const(op_reg, k49)  # 'q'
        m_siz = eq_const(op_reg, k47)  # 's'
        m_cnt = eq_const(op_reg, k63)  # 'c'
        m_rst = eq_const(op_reg, k42)  # 'x'

        ra = lookup_parent(a_val)
        rb = lookup_parent(b_val)

        same_comp = eq_reg(ra, rb)
        diff_comp = mask_low4(un(same_comp, (1, 0, 0)))
        res_uni = mux_select(diff_comp, k49, k48)
        res_qry = mux_select(same_comp, k49, k48)
        drop(same_comp)

        # Union: for every i, if P[i] == rb and m_uni && diff_comp, set P[i] = ra
        do_merge = keep(m_uni, diff_comp)
        drop(diff_comp)
        for i in range(CAP):
            is_rb = eq_reg(p_regs[i], rb)
            wr_m = keep(do_merge, is_rb)
            drop(is_rb)
            mux_update(p_regs[i], ra, wr_m)
            drop(wr_m)
        drop(do_merge)
        drop(rb)

        # Reset: P[i] = '0' + i on 'x'
        for i in range(CAP):
            mux_update(p_regs[i], k_node_ch[i], m_rst)

        # Component size of a: count i with P[i] == ra
        res_siz = copy(k48)
        for i in range(CAP):
            eq_ra = eq_reg(p_regs[i], ra)
            inc = keep(k1, eq_ra)
            drop(eq_ra)
            nxt = mask_low4(add_in_loop(res_siz, inc, rounds))
            drop(inc)
            drop(res_siz)
            res_siz = nxt

        # Number of connected components: count i with P[i] == '0' + i
        res_cnt = copy(k48)
        for i in range(CAP):
            is_root = eq_const(p_regs[i], k_node_neg[i])
            inc = keep(k1, is_root)
            drop(is_root)
            nxt = mask_low4(add_in_loop(res_cnt, inc, rounds))
            drop(inc)
            drop(res_cnt)
            res_cnt = nxt

        # Output mux
        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        res = keep(res_uni, m_uni)
        res = acc_term(res, ra, m_fnd)
        res = acc_term(res, res_qry, m_qry)
        res = acc_term(res, res_siz, m_siz)
        res = acc_term(res, res_cnt, m_cnt)
        res = acc_term(res, k52, m_rst)

        for dm in (
            m_uni, m_fnd, m_qry, m_siz, m_cnt, m_rst,
            ra, res_uni, res_qry, res_siz, res_cnt,
        ):
            drop(dm)
        sc_eval.keep(res)

    drop(op_reg)
    drop(a_val)
    drop(b_val)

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

    return LispDsu4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "P0": p_regs[0], "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
