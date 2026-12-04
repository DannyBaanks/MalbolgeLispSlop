"""H111: Re-executable fixed19 O(1) Indirect RAM VM (81 addressable cells 00..80 via movd).

First gate of the MBIR v1 architecture (`docs/MBIR_V1_ARCHITECTURE.md`):
proves O(1)-code-size dynamic indirect memory (`mem_read` / `mem_write`) on
`bolge19` / `fast20` using native Malbolge `movd` (`D = mem[D]`) with a
stride-81 return-anchor cell (`BASE_HI + idx * 81 + 94 -> D_ANCHOR`) so `D`
deterministically re-anchors onto the static `Laps` rail after every indirect
access.

Exposes 81 persistent RAM cells (`RAM[00..80]`, initialized to `00`) plus
`ANS` (`!!`) via 9-byte frames `(op ab cd)`, compiled under StrictAlloc with
Zig 0.16 sparse image materialization (H71):

    (W ab cd) -> STORE_MEM: RAM[a] := b, emit b
    (R ab __) -> LOAD_MEM:  emit RAM[a] (non-destructive)
    (A ab cd) -> RMW ADD:   RAM[a] := (RAM[a] + b) % 81, emit RAM[a]
    (X ab cd) -> SWAP:      swap RAM[a] and RAM[b], emit old RAM[a]
    (P ab __) -> CHASE:     emit RAM[RAM[a]] (2-level indirect pointer chase)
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

LOWERING = "fixed19-native-mbir-ram-v1"
_PAD = tuple(padding(i) for i in range(94))

RAM_SIZE = 81
RAM_STRIDE = 81
RAM_BASE_HI = 2 * (3**15)  # 28,697,814: trits 0..14 are 0, trit 15 is 2
D_ANCHOR = 60

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, ram_size: int = RAM_SIZE) -> bytes:
    """Expected stdout of the H111 O(1) Indirect RAM REPL."""
    ram = [0] * ram_size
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
        old_a = ram[a]
        old_b = ram[b]
        if op == ord("W"):
            ram[a] = b
            res = b
        elif op == ord("R"):
            res = old_a
        elif op == ord("A"):
            ram[a] = (old_a + b) % 81
            res = ram[a]
        elif op == ord("X"):
            ram[a], ram[b] = old_b, old_a
            res = old_a
        elif op == ord("P"):
            res = ram[old_a]
        else:
            res = 0
        ans = res
        out.append(48 + res // 10)
        out.append(48 + res % 10)
        idx += 9
    return bytes(out)


@dataclass(frozen=True, slots=True)
class MbirRamRepl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_mbir_ram(
    rounds: int = 3,
    ram_size: int = RAM_SIZE,
    params: dict[str, int] | None = None,
) -> MbirRamRepl:
    if not (1 <= ram_size <= 81):
        raise ValueError(f"ram_size must be in 1..81 for 4-trit indexing, got {ram_size}")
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
    reserved: set[int] = set()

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
            slot = laps.off + at if laps.off is not None else None
            if laps.off is None or (
                slot not in reserved
                and slot < far
                and memory.fits(slot, pointer)
            ):
                break
            lap += 1
            if lap > laps.lap + 400:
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
            if (
                z not in reserved
                and (z + 1 not in reserved)
                and z < far
                and z + 1 < far
                and (memory.free(z) or memory.cells.get(z) == (0, "zero"))
                and memory.fits(z + 1, target_addr - 22)
            ):
                break
            rot_lap += 1
            if rot_lap > laps.lap + 400:
                raise Conflict("no room for zero cell")
        memory.cells[z] = (0, "zero")
        pair("rotate", rot_lap)
        laps.lap = rot_lap
        at = position(rot_lap, "move")
        pair("move", rot_lap)
        laps.off = (target_addr - 22) - at
        crazy(target_addr)

    def indirect_crazy(ptr_reg: RegRef) -> None:
        """Execute crz(A, mem[mem[ptr_reg] + 22]) and re-anchor D via mem[mem[ptr_reg] + 94]."""
        ptr_addr = reg_addr(ptr_reg)
        if not (94 <= ptr_addr <= 221):
            raise Conflict(f"ram ptr cell {ptr_addr} outside 94..221")
        move_any(ptr_addr - 94)
        l2 = laps.lap + 1
        pair("move", l2)
        pair("crazy", l2)
        l3 = l2 + 1
        at3 = pair("move", l3)
        laps.off = D_ANCHOR - at3
        laps.lap = l3 + 1

    def zero_and_indirect_crazy(ptr_reg: RegRef) -> None:
        """Set A = 0, then execute crz(0, mem[mem[ptr_reg] + 22]) and re-anchor D."""
        ptr_addr = reg_addr(ptr_reg)
        if not (94 <= ptr_addr <= 221):
            raise Conflict(f"ram ptr cell {ptr_addr} outside 94..221")
        rot_lap = laps.lap
        while True:
            z = laps.off + position(rot_lap, "rotate")
            if (
                z not in reserved
                and (z + 1 not in reserved)
                and z < far
                and z + 1 < far
                and (memory.free(z) or memory.cells.get(z) == (0, "zero"))
                and memory.fits(z + 1, ptr_addr - 94)
            ):
                break
            rot_lap += 1
            if rot_lap > laps.lap + 400:
                raise Conflict("no room for zero cell (indirect)")
        memory.cells[z] = (0, "zero")
        pair("rotate", rot_lap)
        pair("move", rot_lap)
        l2 = rot_lap + 1
        pair("move", l2)
        pair("crazy", l2)
        l3 = l2 + 1
        at3 = pair("move", l3)
        laps.off = D_ANCHOR - at3
        laps.lap = l3 + 1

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

    reserved.update({entry - PAIR_GAP, entry, entry + PAIR_GAP, *range(p["eof"] + 1, halt_at + 1)})

    def claim_const(val: int, name: str) -> int:
        for addr in range(46, 124):
            if memory.free(addr) and addr not in reserved:
                memory.claim(addr, val, name)
                return addr
        raise Conflict(f"no room for constant {name}")

    k1 = claim_const(1, "k1")     # 1, also -80 mod 81 ('P')
    k2 = claim_const(2, "k2")
    k5 = claim_const(5, "k5")
    k16 = claim_const(16, "k16")  # -65 mod 81 ('A')
    k27 = claim_const(27, "k27")
    k31 = claim_const(31, "k31")  # -50 mod 81
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k48 = claim_const(48, "k48")  # '0', -33 mod 81 ('!')
    k61 = claim_const(61, "k61")  # -20 mod 81
    k71 = claim_const(71, "k71")  # -10 mod 81
    k74 = claim_const(74, "k74")  # -88 mod 81 ('X')
    k75 = claim_const(75, "k75")  # -87 mod 81 ('W')
    k80 = claim_const(80, "k80")  # -82 mod 81 ('R')

    k_base_hi = claim_const(byte_seed(RAM_BASE_HI)[0], "k_base_hi")
    constants.append((k_base_hi, RAM_BASE_HI))

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    ram_ptr = reg_pool.pop(0)  # address >= 128, so 94 <= ram_ptr <= 221
    memory.claim(ans_reg, 0, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    memory.claim(ram_ptr, 0, "ram_ptr")
    for r in reg_pool:
        memory.claim(r, 0, "reg")

    sa = StrictAlloc(reg_pool, reserved, strict=True)
    sa.mark_live(ans_reg, owner="permanent")
    sa.mark_live(ram_ptr, owner="permanent")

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

    def ctrl(k: int, r: int) -> None:
        if k == 0:
            zero_and_access(r)
        elif k == 1:
            zero_and_access(y)
            access_any(r)
        elif k == 2:
            zero_and_access(c2)
            access_any(r)

    def reset(r: int, k: int = 1) -> None:
        ctrl(1, r)
        ctrl(2, r)
        ctrl(0, r)
        if k == 0:
            ctrl(1, r)
        elif k == 2:
            ctrl(2, r)

    def load(r: int) -> None:
        ctrl(2, r)
        ctrl(2, r)

    def mask_low4(r: int) -> int:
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

    def uniform(k: int) -> int:
        r = alloc()
        reset(r, k)
        return r

    def unary_ip(r: int, tbl: tuple[int, int, int]) -> int:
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

    def un(src: int, tbl: tuple[int, int, int]) -> int:
        return unary_ip(copy(src), tbl)

    def cz_consume(a_reg: int, b_r: int) -> int:
        load(a_reg)
        access_any(b_r)
        drop(a_reg)
        return b_r

    def shl(r: int) -> int:
        for _ in range(17):
            rotate_reg(r)
        return r

    def shl4(r: int) -> int:
        """Shift left by 4 trits (* 81) in 18-trit word via 14 right rotations."""
        for _ in range(14):
            rotate_reg(r)
        return r

    def s_full(x: int, y_r: int) -> int:
        left = cz_consume(copy(x), un(y_r, (0, 2, 1)))
        left = unary_ip(left, (2, 1, 0))
        right = cz_consume(un(x, (0, 2, 1)), un(y_r, (2, 2, 0)))
        right = unary_ip(right, (0, 2, 1))
        return cz_consume(left, right)

    def g_full(x: int, y_r: int) -> int:
        g = cz_consume(un(x, (0, 2, 1)), un(y_r, (2, 1, 0)))
        return unary_ip(g, (1, 0, 0))

    def s_01(s: int, c: int) -> int:
        left = cz_consume(copy(s), un(c, (0, 2, 1)))
        right = cz_consume(copy(s), un(s, (0, 2, 0)))
        return unary_ip(cz_consume(left, right), (0, 2, 1))

    def g_01(s: int, c: int) -> int:
        return unary_ip(cz_consume(copy(s), copy(c)), (0, 0, 1))

    def keep(v_r: RegRef, m_r: RegRef) -> RegRef:
        left = cz_consume(copy(v_r), un(v_r, (0, 2, 1)))
        right = cz_consume(un(v_r, (1, 1, 2)), un(m_r, (0, 2, 1)))
        right = unary_ip(right, (0, 2, 1))
        return unary_ip(cz_consume(left, right), (0, 2, 1))

    def oradd(x: int, y_r: int) -> int:
        return unary_ip(cz_consume(un(x, (2, 1, 0)), un(y_r, (1, 0, 2))), (1, 2, 0))

    def oradd_consume(x: int, y_r: int) -> int:
        return unary_ip(cz_consume(unary_ip(x, (2, 1, 0)), unary_ip(y_r, (1, 0, 2))), (1, 2, 0))

    def add_in_loop(x: int, y_r: int, rnds: int) -> int:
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

    def broadcast_t0(r: int) -> int:
        b0 = keep(r, k1)
        drop(r)
        b0_s1 = shl(copy(b0))
        b01 = oradd_consume(b0, b0_s1)
        b23 = shl(shl(copy(b01)))
        return mask_low4(oradd_consume(b01, b23))

    def broadcast_t3_is2(r: int) -> int:
        t3 = unary_ip(keep(r, k27), (0, 0, 1))
        t2 = copy(t3)
        rotate_reg(t2)
        t23 = oradd_consume(t3, t2)
        t01 = copy(t23)
        rotate_reg(t01)
        rotate_reg(t01)
        return mask_low4(oradd_consume(t23, t01))

    def broadcast_t3_is1(r: int) -> int:
        t3 = unary_ip(keep(r, k27), (0, 1, 0))
        t2 = copy(t3)
        rotate_reg(t2)
        t23 = oradd_consume(t3, t2)
        t01 = copy(t23)
        rotate_reg(t01)
        rotate_reg(t01)
        return mask_low4(oradd_consume(t23, t01))

    def is_zero4(r: int) -> int:
        nz = mask_low4(un(r, (0, 1, 1)))
        nz_r1 = copy(nz)
        rotate_reg(nz_r1)
        d01 = oradd_consume(nz, nz_r1)
        d01_r2 = copy(d01)
        rotate_reg(d01_r2)
        rotate_reg(d01_r2)
        any_nz = oradd_consume(d01, d01_r2)
        nz0 = keep(any_nz, k1)
        drop(any_nz)
        eq0 = unary_ip(nz0, (1, 0, 0))
        return broadcast_t0(eq0)

    def eq_const(r: RegRef, k_neg: int) -> RegRef:
        d = mask_low4(add_in_loop(r, k_neg, rounds))
        m = is_zero4(d)
        drop(d)
        return m

    def mux_select(mask: RegRef, a_if_1: RegRef, b_if_0: RegRef) -> RegRef:
        not_m = mask_low4(un(mask, (1, 0, 0)))
        t_a = keep(a_if_1, mask)
        t_b = keep(b_if_0, not_m)
        drop(not_m)
        return oradd_consume(t_a, t_b)

    def read_char() -> RegRef:
        r = alloc()
        reset(tmp_copy, 1)
        reset(r, 1)
        last = position(laps.lap - 1, "crazy")
        put("input", last)
        laps.lap += 1
        access_any(tmp_copy)
        access_any(r)
        return r

    def skip_char() -> None:
        last = position(laps.lap - 1, "crazy")
        put("input", last)
        laps.lap += 1

    def parse_2digit(d1: RegRef, d2: RegRef) -> RegRef:
        m_ans = eq_const(d1, k48)
        n1 = mask_low4(add_in_loop(d1, k33, rounds))
        n2 = mask_low4(add_in_loop(d2, k33, rounds))
        n1_x3 = mask_low4(shl(copy(n1)))
        n1_x9 = mask_low4(shl(copy(n1_x3)))
        drop(n1_x3)
        n1_x10 = mask_low4(add_in_loop(n1_x9, n1, rounds))
        drop(n1_x9)
        drop(n1)
        val = mask_low4(add_in_loop(n1_x10, n2, rounds))
        drop(n1_x10)
        drop(n2)
        res = mux_select(m_ans, ans_reg, val)
        drop(m_ans)
        drop(val)
        return res

    # ── O(1) Indirect RAM Primitives (movd + stride-81 anchor) ────────────────
    def set_ram_ptr(idx_reg: RegRef) -> None:
        """Compute ram_ptr := RAM_BASE_HI + idx_reg * 81 (O(1), zero carries)."""
        idx_s = shl4(copy(idx_reg))
        ptr_v = oradd(k_base_hi, idx_s)
        drop(idx_s)
        copy(ptr_v, ram_ptr)
        drop(ptr_v)

    def indirect_ctrl(k: int, ptr_reg: RegRef) -> None:
        if k == 0:
            zero_and_indirect_crazy(ptr_reg)
        elif k == 1:
            zero_and_access(y)
            indirect_crazy(ptr_reg)
        elif k == 2:
            zero_and_access(c2)
            indirect_crazy(ptr_reg)

    def indirect_reset(ptr_reg: RegRef, k: int = 1) -> None:
        indirect_ctrl(1, ptr_reg)
        indirect_ctrl(2, ptr_reg)
        indirect_ctrl(0, ptr_reg)
        if k == 0:
            indirect_ctrl(1, ptr_reg)
        elif k == 2:
            indirect_ctrl(2, ptr_reg)

    def mem_read(idx_reg: RegRef) -> RegRef:
        """Non-destructive O(1) read of RAM[idx_reg] (masked to 4 trits 0..80)."""
        set_ram_ptr(idx_reg)
        dst = alloc()
        reset(tmp_copy, 1)
        reset(dst, 1)
        indirect_ctrl(2, ram_ptr)
        indirect_ctrl(2, ram_ptr)
        access_any(tmp_copy)
        access_any(dst)
        return mask_low4(dst)

    def mem_write(idx_reg: RegRef, src_reg: RegRef) -> None:
        """O(1) write RAM[idx_reg] := src_reg."""
        set_ram_ptr(idx_reg)
        indirect_reset(ram_ptr, 1)
        reset(tmp_copy, 1)
        load(src_reg)
        access_any(tmp_copy)
        indirect_crazy(ram_ptr)

    # ── Read 9-byte frame: (op ab cd) ─────────────────────────────────────────
    op_r = read_char()
    skip_char()
    a1 = read_char()
    a2 = read_char()
    skip_char()
    b1 = read_char()
    b2 = read_char()
    skip_char()

    a_val = parse_2digit(a1, a2)
    drop(a1)
    drop(a2)
    b_val = parse_2digit(b1, b2)
    drop(b1)
    drop(b2)

    m_w = eq_const(op_r, k75)  # 'W' = 87, -87 mod 81 = 75
    m_r = eq_const(op_r, k80)  # 'R' = 82, -82 mod 81 = 80
    m_a = eq_const(op_r, k16)  # 'A' = 65, -65 mod 81 = 16
    m_x = eq_const(op_r, k74)  # 'X' = 88, -88 mod 81 = 74
    m_p = eq_const(op_r, k1)   # 'P' = 80, -80 mod 81 = 1
    drop(op_r)

    # Dynamic O(1) reads
    old_a = mem_read(a_val)
    old_b = mem_read(b_val)
    sum_a = mask_low4(add_in_loop(old_a, b_val, rounds))

    # Select new RAM[a] value: W -> b, A -> sum_a, X -> old_b, else -> old_a
    t1 = mux_select(m_w, b_val, old_a)
    t2 = mux_select(m_a, sum_a, t1)
    drop(t1)
    new_a = mux_select(m_x, old_b, t2)
    drop(t2)
    drop(old_b)
    mem_write(a_val, new_a)
    drop(new_a)
    drop(a_val)

    # Re-read RAM[b] after RAM[a] write so a == b is preserved for W/A; swap writes old_a
    cur_b = mem_read(b_val)
    new_b = mux_select(m_x, old_a, cur_b)
    drop(cur_b)
    mem_write(b_val, new_b)
    drop(new_b)

    # When op == P, RAM was untouched above, so 2-level pointer chase RAM[old_a] is exact
    chase_a = mem_read(old_a)

    # Select emitted result: W -> b, R -> old_a, A -> sum_a, X -> old_a, P -> chase_a
    r_w = keep(b_val, m_w)
    drop(b_val)
    drop(m_w)
    r_r = keep(old_a, m_r)
    drop(m_r)
    r_a = keep(sum_a, m_a)
    drop(sum_a)
    drop(m_a)
    r_x = keep(old_a, m_x)
    drop(old_a)
    drop(m_x)
    r_p = keep(chase_a, m_p)
    drop(chase_a)
    drop(m_p)

    res = oradd_consume(oradd_consume(r_w, r_r), oradd_consume(r_a, oradd_consume(r_x, r_p)))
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
        r_a_d = keep(rem_sub, cond_mask)
        drop(rem_sub)
        not_c = mask_low4(un(cond_mask, (1, 0, 0)))
        r_b_d = keep(rem, not_c)
        drop(not_c)
        drop(rem)
        rem = oradd_consume(r_a_d, r_b_d)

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

    if jump_b >= RAM_BASE_HI:
        raise Conflict(f"code end {jump_b} overlaps RAM_BASE_HI {RAM_BASE_HI}")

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

    ram_end = RAM_BASE_HI + (ram_size - 1) * RAM_STRIDE + 94
    end = max(jump_b, ram_end)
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

    # Initialize O(1) indirect RAM region: val[i] = 0, anchor[i] = D_ANCHOR
    for i in range(ram_size):
        val_addr = RAM_BASE_HI + i * RAM_STRIDE + 22
        anc_addr = RAM_BASE_HI + i * RAM_STRIDE + 94
        if val_addr in patches or anc_addr in patches:
            raise Conflict(f"RAM slot {i} overlaps existing patch")
        patches[val_addr] = 0
        patches[anc_addr] = D_ANCHOR

    return MbirRamRepl(
        end=end,
        far=far,
        patches=patches,
        cells={
            "ANS": ans_reg,
            "RAM_PTR": ram_ptr,
            "RAM_BASE": RAM_BASE_HI,
            "CODE_END": jump_b,
            "halt": halt_at,
            "landing": landing,
        },
        alloc_summary=sa.summary(),
    )
