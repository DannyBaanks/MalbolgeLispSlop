"""H66: Re-executable fixed19 2x2 Matrix Algebra & Determinant Mini-Lisp VM.

Supports 7-byte frames ``(op a b)`` operating on two 2x2 mutable matrices
``A[0..3]`` = ``[[a00, a01], [a10, a11]]`` and ``B[0..3]`` = ``[[b00, b01], [b10, b11]]``
(single ASCII digits ``'0'..'9'``, initialized to ``'0'``) plus ``ANS`` (``!``),
compiled under StrictAlloc with generation-tagged handles and scope leak checks:

    (a i x) -> A[i] := x (i in '0'..'3'), emit x
    (b i x) -> B[i] := x (i in '0'..'3'), emit x
    (g i _) -> emit A[i]
    (h i _) -> emit B[i]
    (T _ _) -> transpose A in-place (swap A[1], A[2]), emit A[0]
    (t _ _) -> trace(A) = '0' + ((A[0]-'0') + (A[3]-'0')) % 81
    (D _ _) -> abs(det(A)) = '0' + |A[0]*A[3] - A[1]*A[2]| (mod 81 products)
    (A _ _) -> matrix add A := A + B in-place, emit A[0]
    (M _ _) -> matrix multiply A := A * B in-place, emit A[0]
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ._native_eval_add import UNARY
from .cycles import PAIR_GAP, jump_cell, padding, pair_cell, pair_residue
from .native_asm import LAP, STEP, Conflict, Laps, Memory, bootstrap, once, seed as byte_seed
from .native_ir_loop import EOF_WORD, TABLE_LAPS
from .strict_alloc import RegRef, StrictAlloc, reg_addr

LOWERING = "fixed19-native-lisp-mat2-v1"
INIT_CHAR = ord("0")
MAT_SLOTS = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H66 2x2 Matrix Algebra & Determinant VM."""
    mat_a = [initial] * MAT_SLOTS
    mat_b = [initial] * MAT_SLOTS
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
        r2 = stdin[idx + 5]
        v1 = ans if r1 == ord("!") else r1
        v2 = ans if r2 == ord("!") else r2
        slot = v1 - 48
        if op == ord("a"):
            if 0 <= slot < MAT_SLOTS:
                mat_a[slot] = v2
            res = v2
        elif op == ord("b"):
            if 0 <= slot < MAT_SLOTS:
                mat_b[slot] = v2
            res = v2
        elif op == ord("g"):
            res = mat_a[slot] if 0 <= slot < MAT_SLOTS else 0
        elif op == ord("h"):
            res = mat_b[slot] if 0 <= slot < MAT_SLOTS else 0
        elif op == ord("T"):
            mat_a[1], mat_a[2] = mat_a[2], mat_a[1]
            res = mat_a[0]
        elif op == ord("t"):
            res = (48 + ((mat_a[0] - 48) % 81 + (mat_a[3] - 48) % 81) % 81) % 81
        elif op == ord("D"):
            p1 = (((mat_a[0] - 48) % 81) * ((mat_a[3] - 48) % 81)) % 81
            p2 = (((mat_a[1] - 48) % 81) * ((mat_a[2] - 48) % 81)) % 81
            res = (48 + abs(p1 - p2)) % 81
        elif op == ord("A"):
            for i in range(MAT_SLOTS):
                da = (mat_a[i] - 48) % 81
                db = (mat_b[i] - 48) % 81
                mat_a[i] = (48 + (da + db) % 81) % 81
            res = mat_a[0]
        elif op == ord("M"):
            ad = [(x - 48) % 81 for x in mat_a]
            bd = [(x - 48) % 81 for x in mat_b]
            c00 = (ad[0] * bd[0] + ad[1] * bd[2]) % 81
            c01 = (ad[0] * bd[1] + ad[1] * bd[3]) % 81
            c10 = (ad[2] * bd[0] + ad[3] * bd[2]) % 81
            c11 = (ad[2] * bd[1] + ad[3] * bd[3]) % 81
            mat_a = [(48 + c) % 81 for c in (c00, c01, c10, c11)]
            res = mat_a[0]
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispMat2Repl:
    image: bytes
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)


def build_lisp_mat2(rounds: int = 3, params: dict[str, int] | None = None) -> LispMat2Repl:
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
    k13 = claim_const(13, "k13")  # -68 mod 81 ('D')
    k16 = claim_const(16, "k16")  # -65 mod 81 ('A')
    k27 = claim_const(27, "k27")
    k30 = claim_const(30, "k30")  # -51 mod 81 ('3')
    k31 = claim_const(31, "k31")  # -50 mod 81 ('2')
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k46 = claim_const(46, "k46")  # -116 mod 81 ('t')
    k48 = claim_const(48, "k48")  # -33 mod 81 ('!'), +'0'
    k58 = claim_const(58, "k58")  # -104 mod 81 ('h')
    k59 = claim_const(59, "k59")  # -103 mod 81 ('g')
    k64 = claim_const(64, "k64")  # -98 mod 81 ('b')
    k65 = claim_const(65, "k65")  # -97 mod 81 ('a')
    k78 = claim_const(78, "k78")  # -84 mod 81 ('T')
    k_idx = (k33, k32, k31, k30)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    mat_a_regs = [reg_pool.pop(0) for _ in range(MAT_SLOTS)]
    mat_b_regs = [reg_pool.pop(0) for _ in range(MAT_SLOTS)]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(MAT_SLOTS):
        memory.claim(mat_a_regs[i], INIT_CHAR, f"mat_a_{i}")
        memory.claim(mat_b_regs[i], INIT_CHAR, f"mat_b_{i}")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*mat_a_regs, *mat_b_regs, ans_reg):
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

    def cond_swap(reg_i: RegRef, reg_j: RegRef, swap_mask: RegRef) -> None:
        old_i = copy(reg_i)
        old_j = copy(reg_j)
        mux_update(reg_i, old_j, swap_mask)
        mux_update(reg_j, old_i, swap_mask)
        drop(old_i)
        drop(old_j)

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

    def mul_digits(a_char: RegRef, b_char: RegRef) -> RegRef:
        """Multiply (a_char - '0') * (b_char - '0') mod 81 (for digits 0..26)."""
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
        return prod

    def dot2_char(ax: RegRef, bx: RegRef, ay: RegRef, by: RegRef) -> RegRef:
        p1 = mul_digits(ax, bx)
        p2 = mul_digits(ay, by)
        s = mask_low4(add_in_loop(p1, p2, rounds))
        drop(p1)
        drop(p2)
        out = mask_low4(add_in_loop(s, k48, rounds))
        drop(s)
        return out

    op_reg = read_into(skip_before=0)
    r1_reg = read_into(skip_before=1)
    r2_reg = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    put("input", last)

    v1 = resolve_tok(r1_reg)
    drop(r1_reg)
    v2 = resolve_tok(r2_reg)
    drop(r2_reg)

    with sa.scope("mat2_eval") as sc_eval:
        m_set_a = eq_const(op_reg, k65)   # 'a'
        m_set_b = eq_const(op_reg, k64)   # 'b'
        m_get_a = eq_const(op_reg, k59)   # 'g'
        m_get_b = eq_const(op_reg, k58)   # 'h'
        m_trans = eq_const(op_reg, k78)   # 'T'
        m_trace = eq_const(op_reg, k46)   # 't'
        m_det = eq_const(op_reg, k13)     # 'D'
        m_add = eq_const(op_reg, k16)     # 'A'
        m_mul = eq_const(op_reg, k4)      # 'M'

        # 1. (a i x) and (b i x) element writes
        for ar, br, k_i in zip(mat_a_regs, mat_b_regs, k_idx):
            m_slot = eq_const(v1, k_i)
            wr_a = keep(m_set_a, m_slot)
            mux_update(ar, v2, wr_a)
            drop(wr_a)
            wr_b = keep(m_set_b, m_slot)
            mux_update(br, v2, wr_b)
            drop(wr_b)
            drop(m_slot)

        # 2. (T _ _) transpose A in-place: swap A[1] <-> A[2]
        cond_swap(mat_a_regs[1], mat_a_regs[2], m_trans)

        # 3. (A _ _) in-place matrix addition A := A + B
        for ar, br in zip(mat_a_regs, mat_b_regs):
            db = mask_low4(add_in_loop(br, k33, rounds))
            s = mask_low4(add_in_loop(ar, db, rounds))
            drop(db)
            mux_update(ar, s, m_add)
            drop(s)

        # 4. (M _ _) in-place 2x2 matrix multiplication A := A * B
        c00 = dot2_char(mat_a_regs[0], mat_b_regs[0], mat_a_regs[1], mat_b_regs[2])
        c01 = dot2_char(mat_a_regs[0], mat_b_regs[1], mat_a_regs[1], mat_b_regs[3])
        c10 = dot2_char(mat_a_regs[2], mat_b_regs[0], mat_a_regs[3], mat_b_regs[2])
        c11 = dot2_char(mat_a_regs[2], mat_b_regs[1], mat_a_regs[3], mat_b_regs[3])
        for ar, cr in zip(mat_a_regs, (c00, c01, c10, c11)):
            mux_update(ar, cr, m_mul)
            drop(cr)

        # 5. (g i _) and (h i _) element reads
        get_a = uniform(0)
        get_b = uniform(0)
        for ar, br, k_i in zip(mat_a_regs, mat_b_regs, k_idx):
            m_slot = eq_const(v1, k_i)
            pa = keep(ar, m_slot)
            na = oradd(get_a, pa)
            drop(get_a)
            drop(pa)
            get_a = na
            pb = keep(br, m_slot)
            nb = oradd(get_b, pb)
            drop(get_b)
            drop(pb)
            get_b = nb
            drop(m_slot)

        # 6. (t _ _) trace(A) = A[0] + (A[3] - '0')
        da3 = mask_low4(add_in_loop(mat_a_regs[3], k33, rounds))
        trace_val = mask_low4(add_in_loop(mat_a_regs[0], da3, rounds))
        drop(da3)

        # 7. (D _ _) abs(det(A)) = '0' + |A[0]*A[3] - A[1]*A[2]|
        p_diag = mul_digits(mat_a_regs[0], mat_a_regs[3])
        p_anti = mul_digits(mat_a_regs[1], mat_a_regs[2])
        ge = ge_0_to_80(p_diag, p_anti)
        hi_p = copy(p_anti)
        mux_update(hi_p, p_diag, ge)
        lo_p = copy(p_diag)
        mux_update(lo_p, p_anti, ge)
        drop(ge)
        drop(p_diag)
        drop(p_anti)
        lo_inv = un(lo_p, (2, 1, 0))
        drop(lo_p)
        lo_neg = mask_low4(add_in_loop(lo_inv, k1, rounds))
        drop(lo_inv)
        det_abs = mask_low4(add_in_loop(hi_p, lo_neg, rounds))
        drop(hi_p)
        drop(lo_neg)
        det_val = mask_low4(add_in_loop(det_abs, k48, rounds))
        drop(det_abs)

        # Combine selected output
        m_set_ab = oradd(m_set_a, m_set_b)
        drop(m_set_a)
        drop(m_set_b)
        m_a0_tmp = oradd(m_trans, m_add)
        drop(m_trans)
        drop(m_add)
        m_a0 = oradd(m_a0_tmp, m_mul)
        drop(m_a0_tmp)
        drop(m_mul)

        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        res = keep(v2, m_set_ab)
        drop(m_set_ab)
        res = acc_term(res, get_a, m_get_a)
        drop(get_a)
        drop(m_get_a)
        res = acc_term(res, get_b, m_get_b)
        drop(get_b)
        drop(m_get_b)
        res = acc_term(res, mat_a_regs[0], m_a0)
        drop(m_a0)
        res = acc_term(res, trace_val, m_trace)
        drop(trace_val)
        drop(m_trace)
        res = acc_term(res, det_val, m_det)
        drop(det_val)
        drop(m_det)
        sc_eval.keep(res)

    drop(op_reg)
    drop(v1)
    drop(v2)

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
    return LispMat2Repl(
        image,
        {"ANS": ans_reg, "A0": mat_a_regs[0], "B0": mat_b_regs[0], "C2": c2, "M80": m80, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
