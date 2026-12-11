"""H110: Re-executable fixed19 streaming depth-3 nested S-expression Mini-Lisp VM v19.

Extends H105 (v18) with native `J` (mod-10 add: '0' + ((a-'0')+(b-'0'))%10)
and `V` (mod-10 sub: '0' + ((a-'0')-(b-'0'))%10) binary operators (41 native
operators total), compiled under StrictAlloc with generation-tagged handles,
scope-based leak checking, and Zig 0.16 sparse image materialization (H71):

    (+ a b)     -> add
    (- a b)     -> subtract
    (* a b)     -> multiply (0..9)
    (/ a b)     -> integer quotient (0 if b == 0)
    (% a b)     -> integer remainder (0 if b == 0)
    (m a b)     -> min(a, b)
    (M a b)     -> max(a, b)
    (# a b)     -> abs-diff |a - b|
    (^ a b)     -> '1' if a != b else '0'
    (L a b)     -> '1' if a <= b else '0'
    (G a b)     -> '1' if a >= b else '0'
    (X a b)     -> XOR:     '1' if (a != '0') != (b != '0') else '0'
    (E a b)     -> XNOR:    '1' if (a != '0') == (b != '0') else '0'
    (I a b)     -> IMPLIES: '1' if (a == '0') or (b != '0') else '0'
    (B a b)     -> NAND:    '1' if not (a != '0' and b != '0') else '0'
    (R a b)     -> NOR:     '1' if (a == '0') and (b == '0') else '0'
    (Y a b)     -> NIF:     '1' if (a != '0') and (b == '0') else '0'
    (W a b)     -> CIMP:    '1' if (b == '0') or (a != '0') else '0'
    (Z a b)     -> CNIF:    '1' if (a == '0') and (b != '0') else '0'
    (S a b)     -> SAT-ADD: min('9', a + (b - '0'))
    (U a b)     -> SAT-SUB: max('0', a - (b - '0'))
    (F a b)     -> FLOOR-AVG: '0' + ((a - '0') + (b - '0')) // 2
    (H a b)     -> CEIL-AVG:  '0' + ((a - '0') + (b - '0') + 1) // 2
    (J a b)     -> MOD10-ADD: '0' + ((a - '0') + (b - '0')) % 10
    (V a b)     -> MOD10-SUB: '0' + ((a - '0') - (b - '0')) % 10
    (= a b)     -> '1' if a == b else '0'
    (< a b)     -> '1' if a <  b else '0'
    (> a b)     -> '1' if a >  b else '0'
    (A a b)     -> AND: '1' if a != '0' and b != '0' else '0'
    (O a b)     -> OR:  '1' if a != '0' or  b != '0' else '0'
    (N a _)     -> NOT: '1' if a == '0' else '0'
    (? c v)     -> 'v' if c != '0' else '0'
    (s var v)   -> set variable x/p := v, return v
    (P v _)     -> push v onto explicit data stack
    (K _ _)     -> pop from explicit data stack
    (T _ _)     -> top of explicit data stack
    (D op k)    -> DEF: define f(p, q) = (op p q) if k == '.' else (op p k)
    (C a b)     -> CALL: evaluate f(a, b)
    (c a b)     -> CONS: allocate ptr=hp, car[ptr]=a, cdr[ptr]=b, hp+=1, return ptr
    (a p _)     -> CAR: return car[p]
    (d p _)     -> CDR: return cdr[p]

Atoms resolve `'0'..'9'`, `'x'`, `'p'`, `'!'` (`ANS`), `'.'`, `'_'`,
and binary ops (`+`, `-`, `*`, `/`, `%`, `m`, `M`, `#`, `^`, `L`, `G`, `X`, `E`, `I`, `B`, `R`, `Y`, `W`, `Z`, `S`, `U`, `F`, `H`, `J`, `V`, `=`, `<`, `>`) when used as arguments.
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

LOWERING = "fixed19-native-lisp-v19"
INIT_CHAR = ord("0")
STACK_DEPTH = 3
DATA_STACK_SIZE = 2
CONS_SLOTS = 2
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 5589, "P": 68,
    "emit_tgt": 70, "skip_tgt": 76,
    "far": 85 * 243,
}


def _seed_align(addr: int) -> int:
    k = 4
    while True:
        step = 3**k
        aligned = ((addr + step - 1) // step) * step
        if aligned // step < 128:
            return aligned
        k += 1


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H110 streaming depth-3 Mini-Lisp VM v19."""
    var_x = initial
    var_p = initial
    dstk: list[int] = []
    cars = [initial] * CONS_SLOTS
    cdrs = [initial] * CONS_SLOTS
    hp = initial
    fn_op = ord("+")
    fn_k = ord(".")
    ans = initial

    ops: list[int] = []
    args: list[list[int]] = []
    out = bytearray()

    bin_ops = {
        ord("+"), ord("-"), ord("*"), ord("/"), ord("%"),
        ord("m"), ord("M"), ord("#"), ord("^"), ord("L"), ord("G"),
        ord("X"), ord("E"), ord("I"), ord("B"), ord("R"), ord("Y"), ord("W"), ord("Z"),
        ord("S"), ord("U"), ord("F"), ord("H"), ord("J"), ord("V"),
        ord("="), ord("<"), ord(">"),
    }
    kw_ops = {
        ord("?"), ord("s"), ord("D"), ord("C"),
        ord("c"), ord("a"), ord("d"), ord("A"), ord("O"), ord("N"),
        ord("P"), ord("K"), ord("T"),
    }
    all_ops = bin_ops | kw_ops

    def eval_binop(op: int, a: int, b: int) -> int:
        if op == ord("+"):
            return (a + (b - 48)) % 81
        if op == ord("-"):
            return (a - (b - 48)) % 81
        if op == ord("*"):
            return (48 + (((a - 48) % 81) * ((b - 48) % 81))) % 81
        if op == ord("/"):
            ad = (a - 48) % 81
            bd = (b - 48) % 81
            return (48 + (ad // bd)) if bd != 0 else ord("0")
        if op == ord("%"):
            ad = (a - 48) % 81
            bd = (b - 48) % 81
            return (48 + (ad % bd)) if bd != 0 else ord("0")
        if op == ord("m"):
            return a if a < b else b
        if op == ord("M"):
            return b if a < b else a
        if op == ord("#"):
            return (48 + abs(a - b)) % 81
        if op == ord("^"):
            return ord("1") if a != b else ord("0")
        if op == ord("L"):
            return ord("1") if a <= b else ord("0")
        if op == ord("G"):
            return ord("1") if a >= b else ord("0")
        if op == ord("X"):
            return ord("1") if ((a != ord("0")) != (b != ord("0"))) else ord("0")
        if op == ord("E"):
            return ord("1") if ((a != ord("0")) == (b != ord("0"))) else ord("0")
        if op == ord("I"):
            return ord("1") if ((a == ord("0")) or (b != ord("0"))) else ord("0")
        if op == ord("B"):
            return ord("1") if not ((a != ord("0")) and (b != ord("0"))) else ord("0")
        if op == ord("R"):
            return ord("1") if ((a == ord("0")) and (b == ord("0"))) else ord("0")
        if op == ord("Y"):
            return ord("1") if ((a != ord("0")) and (b == ord("0"))) else ord("0")
        if op == ord("W"):
            return ord("1") if ((b == ord("0")) or (a != ord("0"))) else ord("0")
        if op == ord("Z"):
            return ord("1") if ((a == ord("0")) and (b != ord("0"))) else ord("0")
        if op == ord("S"):
            s = a + (b - 48)
            return ord("9") if s > ord("9") else (s % 81)
        if op == ord("U"):
            return ord("0") if a < b else (48 + (a - b)) % 81
        if op == ord("F"):
            return 48 + (((a - 48) % 81) + ((b - 48) % 81)) // 2
        if op == ord("H"):
            return 48 + (((a - 48) % 81) + ((b - 48) % 81) + 1) // 2
        if op == ord("J"):
            return 48 + (((a - 48) % 81) + ((b - 48) % 81)) % 10
        if op == ord("V"):
            return 48 + (((a - 48) % 81) - ((b - 48) % 81)) % 10
        if op == ord("="):
            return ord("1") if a == b else ord("0")
        if op == ord("<"):
            return ord("1") if a < b else ord("0")
        return ord("1") if a > b else ord("0")

    arg_tokens: list[list[int]] = []

    def push_arg(val: int, tok: int = 0) -> None:
        if args and len(args[-1]) < 2:
            args[-1].append(val)
            arg_tokens[-1].append(tok)

    for ch in stdin:
        if ch == 0:
            break
        if ch == ord("("):
            ops.append(0)
            args.append([])
            arg_tokens.append([])
        elif ch == ord(")"):
            if not ops:
                continue
            op = ops.pop()
            argv = args.pop()
            tokv = arg_tokens.pop()
            a = argv[0] if len(argv) > 0 else initial
            b = argv[1] if len(argv) > 1 else initial
            ta = tokv[0] if len(tokv) > 0 else 0

            if op in bin_ops:
                res = eval_binop(op, a, b)
            elif op == ord("C"):
                arg2 = b if fn_k == ord(".") else fn_k
                res = eval_binop(fn_op, a, arg2)
            elif op == ord("?"):
                res = b if a != ord("0") else ord("0")
            elif op == ord("A"):
                res = ord("1") if (a != ord("0") and b != ord("0")) else ord("0")
            elif op == ord("O"):
                res = ord("1") if (a != ord("0") or b != ord("0")) else ord("0")
            elif op == ord("N"):
                res = ord("1") if a == ord("0") else ord("0")
            elif op == ord("s"):
                if ta == ord("p"):
                    var_p = b
                else:
                    var_x = b
                res = b
            elif op == ord("P"):
                if len(dstk) < DATA_STACK_SIZE:
                    dstk.append(a)
                res = a
            elif op == ord("K"):
                res = dstk.pop() if dstk else initial
            elif op == ord("T"):
                res = dstk[-1] if dstk else initial
            elif op == ord("D"):
                fn_op = a
                fn_k = b
                res = b
            elif op == ord("c"):
                slot = hp - 48
                res = hp
                if 0 <= slot < CONS_SLOTS:
                    cars[slot] = a
                    cdrs[slot] = b
                hp = (hp + 1) % 81
            elif op == ord("a"):
                slot = a - 48
                res = cars[slot] if 0 <= slot < CONS_SLOTS else initial
            elif op == ord("d"):
                slot = a - 48
                res = cdrs[slot] if 0 <= slot < CONS_SLOTS else initial
            else:
                res = initial

            res &= 0xFF
            if not ops:
                ans = res
                out.append(res)
            else:
                push_arg(res, 0)
        elif ch in all_ops and ops and ops[-1] == 0:
            ops[-1] = ch
        elif (
            ord("0") <= ch <= ord("9")
            or ch in (ord("x"), ord("p"), ord("!"), ord("."), ord("_"))
            or (ch in bin_ops and ops and ops[-1] != 0)
        ):
            if ch == ord("x"):
                val = var_x
            elif ch == ord("p"):
                val = var_p
            elif ch == ord("!"):
                val = ans
            else:
                val = ch
            push_arg(val, ch)

    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispV19Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_v19(rounds: int = 3, params: dict[str, int] | None = None) -> LispV19Repl:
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
            slot = laps.off + at if laps.off is not None else None
            if laps.off is None or (
                slot not in reserved
                and not (150 <= slot < 230)
                and slot < far
                and memory.fits(slot, pointer)
            ):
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
            if (
                z not in reserved
                and (z + 1 not in reserved)
                and not (150 <= z < 230)
                and not (150 <= z + 1 < 230)
                and z < far
                and z + 1 < far
                and (memory.free(z) or memory.cells.get(z) == (0, "zero"))
                and memory.fits(z + 1, target_addr - 22)
            ):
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
    for lag in (-PAIR_GAP, 0, PAIR_GAP):
        memory.claim(entry + lag, y - 22)

    halt_at = p["halt"] + 1
    memory.claim(halt_at, once("halt", halt_at), "halt")

    reserved = {
        entry - PAIR_GAP, entry, entry + PAIR_GAP,
        p["emit_tgt"], p["emit_tgt"] + 5, p["emit_tgt"] + 5 - PAIR_GAP,
        p["skip_tgt"], p["skip_tgt"] + 5, p["skip_tgt"] + 5 - PAIR_GAP,
        *range(p["eof"] + 1, halt_at + 1),
    }

    low_slots = [r for r in range(123, 107, -1) if memory.free(r) and r not in reserved]
    tmp_copy = low_slots[0]
    ch_reg_slot = low_slots[1]
    zero_p = 124
    memory.claim(tmp_copy, 0, "tmp_copy")
    memory.claim(ch_reg_slot, 0, "ch_reg")
    memory.claim(zero_p, 0, "zero_p")

    access_any(tmp_copy)
    access_any(ch_reg_slot)
    access_any(y)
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
    for address, value in constants:
        memory.claim(address, byte_seed(value)[0], "seed")

    def claim_const(val: int, name: str) -> int:
        for addr in (43, 44, *range(46, 51), *range(52, 59), *range(61, 82), *range(83, 97)):
            if memory.free(addr) and addr not in reserved:
                memory.claim(addr, val, name)
                return addr
        raise Conflict(f"no room for constant {name}")

    k1 = claim_const(1, "k1")     # -80 mod 81 ('P')
    k2 = claim_const(2, "k2")     # -79 mod 81 ('O')
    k3 = claim_const(3, "k3")     # -78 mod 81 ('N')
    k6 = claim_const(6, "k6")     # -75 mod 81 ('K')
    k13 = claim_const(13, "k13")   # -68 mod 81 ('D')
    k14 = claim_const(14, "k14")   # -67 mod 81 ('C')
    k16 = claim_const(16, "k16")   # -65 mod 81 ('A')
    k18 = claim_const(18, "k18")   # -63 mod 81 ('?')
    k19 = claim_const(19, "k19")   # -62 mod 81 ('>')
    k20 = claim_const(20, "k20")   # -61 mod 81 ('=')
    k21 = claim_const(21, "k21")   # -60 mod 81 ('<')
    k23 = claim_const(23, "k23")   # -58 mod 81 ('9'+1)
    k27 = claim_const(27, "k27")
    k32 = claim_const(32, "k32")   # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")   # -48 mod 81 ('0')
    k35 = claim_const(35, "k35")   # -46 mod 81 ('.')
    k36 = claim_const(36, "k36")   # -45 mod 81 ('-')
    k38 = claim_const(38, "k38")   # -43 mod 81 ('+')
    k39 = claim_const(39, "k39")   # -42 mod 81 ('*')
    memory.claim(42, 40, "pointer")
    k40 = 42                       # -41 mod 81 (')') — shared with bootstrap pointer 40
    k41 = claim_const(41, "k41")   # -40 mod 81 ('(')
    k42 = claim_const(42, "k42")   # -120 mod 81 ('x')
    k47 = claim_const(47, "k47")   # -115 mod 81 ('s')
    k48 = claim_const(48, "k48")   # +'0', -33 ('!')
    k49 = claim_const(49, "k49")
    k50 = claim_const(50, "k50")   # -112 mod 81 ('p')
    k62 = claim_const(62, "k62")   # -100 mod 81 ('d')
    k63 = claim_const(63, "k63")   # -99 mod 81 ('c')
    k65 = claim_const(65, "k65")   # -97 mod 81 ('a')
    k67 = claim_const(67, "k67")   # -95 mod 81 ('_')
    k78 = claim_const(78, "k78")   # -3 mod 81
    k79 = claim_const(79, "k79")   # -2 mod 81
    k80 = claim_const(80, "k80")   # -1 mod 81
    k_slot_neg = (k80, k79, k78)
    k_idx = (k33, k32)
    k_cons_idx = (k33, k32)

    pool_addrs = (*range(127, 150), *range(108, 124), *range(96, 108))
    reg_pool = [
        r
        for r in pool_addrs
        if memory.free(r) and r not in reserved
    ]
    sp_reg = reg_pool.pop(0)
    op_regs = [reg_pool.pop(0) for _ in range(STACK_DEPTH)]
    v1_regs = [reg_pool.pop(0) for _ in range(STACK_DEPTH)]
    v2_regs = [reg_pool.pop(0) for _ in range(STACK_DEPTH)]
    ac_regs = [reg_pool.pop(0) for _ in range(STACK_DEPTH)]
    var_x = reg_pool.pop(0)
    var_p = reg_pool.pop(0)
    ans_reg = reg_pool.pop(0)
    fn_op_reg = reg_pool.pop(0)
    fn_k_reg = reg_pool.pop(0)
    dstk_regs = [reg_pool.pop(0) for _ in range(DATA_STACK_SIZE)]
    dsp_reg = reg_pool.pop(0)
    car_regs = [reg_pool.pop(0) for _ in range(CONS_SLOTS)]
    cdr_regs = [reg_pool.pop(0) for _ in range(CONS_SLOTS)]
    hp_reg = reg_pool.pop(0)
    emit_flag_reg = reg_pool.pop(0)
    out_char_reg = reg_pool.pop(0)

    memory.claim(sp_reg, 0, "sp_reg")
    for i in range(STACK_DEPTH):
        memory.claim(op_regs[i], 0, f"op_{i}")
        memory.claim(v1_regs[i], INIT_CHAR, f"v1_{i}")
        memory.claim(v2_regs[i], INIT_CHAR, f"v2_{i}")
        memory.claim(ac_regs[i], 0, f"ac_{i}")
    memory.claim(var_x, INIT_CHAR, "var_x")
    memory.claim(var_p, INIT_CHAR, "var_p")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(fn_op_reg, ord("+"), "fn_op")
    memory.claim(fn_k_reg, ord("."), "fn_k")
    for i, dr in enumerate(dstk_regs):
        memory.claim(dr, INIT_CHAR, f"dstk_{i}")
    memory.claim(dsp_reg, 0, "dsp_reg")
    for i in range(CONS_SLOTS):
        memory.claim(car_regs[i], INIT_CHAR, f"car_{i}")
        memory.claim(cdr_regs[i], INIT_CHAR, f"cdr_{i}")
    memory.claim(hp_reg, INIT_CHAR, "hp_reg")
    memory.claim(emit_flag_reg, 0, "emit_flag")
    memory.claim(out_char_reg, 0, "out_char")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (
        sp_reg, var_x, var_p, ans_reg, fn_op_reg, fn_k_reg,
        dsp_reg, hp_reg, emit_flag_reg, out_char_reg,
        *op_regs, *v1_regs, *v2_regs, *ac_regs, *dstk_regs, *car_regs, *cdr_regs,
    ):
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

    def keep_consume_m(v_r: RegRef, m_r: RegRef) -> RegRef:
        """Like keep(v_r, m_r), consuming m_r in-place to save 1 peak scratch reg."""
        left = cz_consume(copy(v_r), un(v_r, (0, 2, 1)))
        right = cz_consume(un(v_r, (1, 1, 2)), unary_ip(m_r, (0, 2, 1)))
        right = unary_ip(right, (0, 2, 1))
        return unary_ip(cz_consume(left, right), (0, 2, 1))

    def oradd(x: int, y_r: int) -> int:
        return unary_ip(cz_consume(un(x, (2, 1, 0)), un(y_r, (1, 0, 2))), (1, 2, 0))

    def oradd_consume(x: int, y_r: int) -> int:
        return unary_ip(cz_consume(unary_ip(x, (2, 1, 0)), unary_ip(y_r, (1, 0, 2))), (1, 2, 0))

    def or_all(*regs: int) -> int:
        acc = copy(regs[0])
        for r in regs[1:]:
            nxt = oradd(acc, r)
            drop(acc)
            acc = nxt
        return acc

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
        drop(r)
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

    def eq_const_sum(r: RegRef, ka: int, kb: int) -> RegRef:
        """eq_const(r, (ka + kb) mod 81) without dedicating a new constant cell."""
        t = mask_low4(add_in_loop(r, ka, rounds))
        m = eq_const(t, kb)
        drop(t)
        return m

    def fold_eq_any(val_r: int, k_list: tuple[int, ...]) -> int:
        acc = eq_const(val_r, k_list[0])
        for k in k_list[1:]:
            t = eq_const(val_r, k)
            nxt = oradd(acc, t)
            drop(acc)
            drop(t)
            acc = nxt
        return acc

    def mul_0_to_9(a_r: int, b_r: int) -> int:
        prod = uniform(0)
        a_scaled = a_r
        b_cur = b_r
        for step in range(3):
            t0 = keep(b_cur, k1)
            eq1_b0 = un(t0, (0, 1, 0))
            drop(t0)
            m1 = broadcast_t0(eq1_b0)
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

    def mux_select(mask: int, a_if_1: int, b_if_0: int) -> int:
        not_m = mask_low4(un(mask, (1, 0, 0)))
        pa = keep(a_if_1, mask)
        pb = keep(b_if_0, not_m)
        drop(not_m)
        return oradd_consume(pa, pb)

    def mux_update(reg: int, new_val: int, wr_mask: int) -> None:
        updated = mux_select(wr_mask, new_val, reg)
        copy(updated, reg)
        drop(updated)

    def eval_binop_regs(v1_r: int, v2_r: int, get_op: callable) -> int:
        a_num = mask_low4(add_in_loop(v1_r, k33, rounds))
        b_num = mask_low4(add_in_loop(v2_r, k33, rounds))
        prod_num = mul_0_to_9(a_num, b_num)
        res_mul = mask_low4(add_in_loop(prod_num, k48, rounds))
        drop(prod_num)
        op_r = get_op()
        m_mul = eq_const(op_r, k39)
        acc = keep(res_mul, m_mul)
        drop(res_mul)
        drop(m_mul)

        m_plus = eq_const(op_r, k38)
        y_plus = mask_low4(add_in_loop(v2_r, k33, rounds))
        res_add = mask_low4(add_in_loop(v1_r, y_plus, rounds))
        drop(y_plus)
        k_plus = keep(res_add, m_plus)
        drop(res_add)
        drop(m_plus)
        acc1 = oradd(acc, k_plus)
        drop(acc)
        drop(k_plus)

        m_minus = eq_const(op_r, k36)
        v2_comp = mask_low4(un(v2_r, (2, 1, 0)))
        y_minus = mask_low4(add_in_loop(v2_comp, k49, rounds))
        drop(v2_comp)
        res_sub = mask_low4(add_in_loop(v1_r, y_minus, rounds))
        drop(y_minus)
        k_minus = keep(res_sub, m_minus)
        drop(res_sub)
        drop(m_minus)
        acc2 = oradd(acc1, k_minus)
        drop(acc1)
        drop(k_minus)

        v2_inv = un(v2_r, (2, 1, 0))
        v2_neg = mask_low4(add_in_loop(v2_inv, k1, rounds))
        drop(v2_inv)
        diff = mask_low4(add_in_loop(v1_r, v2_neg, rounds))
        drop(v2_neg)

        c_eq = is_zero4(diff)
        not_eq = mask_low4(un(c_eq, (1, 0, 0)))
        b_eq = keep(c_eq, k1)
        drop(c_eq)
        res_eq = oradd(k48, b_eq)
        drop(b_eq)
        m_eq = eq_const(op_r, k20)
        k_eq = keep(res_eq, m_eq)
        drop(res_eq)
        drop(m_eq)
        acc3 = oradd(acc2, k_eq)
        drop(acc2)
        drop(k_eq)

        c_lt = broadcast_t3_is2(diff)
        not_lt = mask_low4(un(c_lt, (1, 0, 0)))
        b_lt = keep(c_lt, k1)
        drop(c_lt)
        res_lt = oradd(k48, b_lt)
        drop(b_lt)
        m_lt = eq_const(op_r, k21)
        k_lt = keep(res_lt, m_lt)
        drop(res_lt)
        drop(m_lt)
        acc4 = oradd(acc3, k_lt)
        drop(acc3)
        drop(k_lt)

        c_gt = keep(not_eq, not_lt)
        drop(not_eq)
        drop(not_lt)
        b_gt = keep(c_gt, k1)
        drop(c_gt)
        res_gt = oradd(k48, b_gt)
        drop(b_gt)
        m_gt = eq_const(op_r, k19)
        drop(op_r)
        k_gt = keep(res_gt, m_gt)
        drop(res_gt)
        drop(m_gt)
        out_r = oradd(acc4, k_gt)
        drop(acc4)
        drop(k_gt)

        # Native single-digit integer division and modulo (/, %), verified
        # leak-free via StrictAlloc.scope(). Runs after mul/add/sub/cmp so
        # only out_r (1 reg) is live from earlier binops.
        with sa.scope("divmod_digits") as sc_dm:
            r_reg = mask_low4(add_in_loop(v1_r, k33, rounds))
            q_reg = uniform(0)
            b_num = mask_low4(add_in_loop(v2_r, k33, rounds))
            b_inv = mask_low4(un(b_num, (2, 1, 0)))
            drop(b_num)
            b_neg = mask_low4(add_in_loop(b_inv, k1, rounds))
            drop(b_inv)
            for _ in range(9):
                diff_dm = mask_low4(add_in_loop(r_reg, b_neg, rounds))
                c_lt_dm = broadcast_t3_is2(copy(diff_dm))
                geq = mask_low4(un(c_lt_dm, (1, 0, 0)))
                drop(c_lt_dm)
                pa_dm = keep(diff_dm, geq)
                drop(diff_dm)
                not_geq = mask_low4(un(geq, (1, 0, 0)))
                pb_dm = keep_consume_m(r_reg, not_geq)
                drop(r_reg)
                r_reg = oradd_consume(pa_dm, pb_dm)
                q_inc = keep(geq, k1)
                drop(geq)
                q_new = mask_low4(add_in_loop(q_reg, q_inc, 2))
                drop(q_reg)
                q_reg = q_new
                drop(q_inc)
            drop(b_neg)
            b_num2 = mask_low4(add_in_loop(v2_r, k33, rounds))
            b_zero = is_zero4(b_num2)
            drop(b_num2)
            b_nonzero = mask_low4(un(b_zero, (1, 0, 0)))
            drop(b_zero)
            q_digit = keep(q_reg, b_nonzero)
            drop(q_reg)
            r_digit = keep(r_reg, b_nonzero)
            drop(r_reg)
            drop(b_nonzero)
            sc_dm.keep(q_digit, r_digit)

        op_r2 = get_op()
        res_div = mask_low4(add_in_loop(q_digit, k48, rounds))
        drop(q_digit)
        m_div = eq_const_sum(op_r2, k33, k1)   # '/' = 47, -47 mod 81 = 34 = 33 + 1
        k_div = keep(res_div, m_div)
        drop(res_div)
        drop(m_div)
        out_r = oradd_consume(out_r, k_div)

        res_mod = mask_low4(add_in_loop(r_digit, k48, rounds))
        drop(r_digit)
        m_mod = eq_const_sum(op_r2, k38, k6)   # '%' = 37, -37 mod 81 = 44 = 38 + 6
        k_mod = keep(res_mod, m_mod)
        drop(res_mod)
        drop(m_mod)
        out_r = oradd_consume(out_r, k_mod)

        # Native boolean XOR (X), XNOR/IFF (E), IMPLIES (I), and NAND (B) under StrictAlloc scopes
        with sa.scope("xor_xnor_logic") as sc_xe:
            v1_z = eq_const(v1_r, k33)
            v2_z = eq_const(v2_r, k33)
            v1_nz = mask_low4(un(v1_z, (1, 0, 0)))
            v2_nz = mask_low4(un(v2_z, (1, 0, 0)))
            both_z = keep(v1_z, v2_z)
            both_nz = keep(v1_nz, v2_nz)
            drop(v1_z)
            drop(v2_z)
            drop(v1_nz)
            drop(v2_nz)
            xnor_m = oradd_consume(both_z, both_nz)
            xor_m = mask_low4(un(xnor_m, (1, 0, 0)))
            xnor_bit = keep(xnor_m, k1)
            drop(xnor_m)
            xor_bit = keep(xor_m, k1)
            drop(xor_m)
            res_xnor = oradd(k48, xnor_bit)
            drop(xnor_bit)
            res_xor = oradd(k48, xor_bit)
            drop(xor_bit)
            sc_xe.keep(res_xor, res_xnor)

        m_xor = eq_const_sum(op_r2, k38, k36)   # 'X' = 88, -88 mod 81 = 74 = 38 + 36
        k_xor = keep(res_xor, m_xor)
        drop(res_xor)
        drop(m_xor)
        out_r = oradd_consume(out_r, k_xor)

        m_xnor = eq_const_sum(op_r2, k13, k80)  # 'E' = 69, -69 mod 81 = 12 = (13 + 80) % 81
        k_xnor = keep(res_xnor, m_xnor)
        drop(res_xnor)
        drop(m_xnor)
        out_r = oradd_consume(out_r, k_xnor)

        with sa.scope("imp_nand_logic") as sc_ib:
            v1_z2 = eq_const(v1_r, k33)
            v1_nz2 = mask_low4(un(v1_z2, (1, 0, 0)))
            drop(v1_z2)
            v2_z2 = eq_const(v2_r, k33)
            not_imp = keep(v1_nz2, v2_z2)
            imp_m = mask_low4(un(not_imp, (1, 0, 0)))
            drop(not_imp)
            v2_nz2 = mask_low4(un(v2_z2, (1, 0, 0)))
            drop(v2_z2)
            both_nz2 = keep(v1_nz2, v2_nz2)
            drop(v1_nz2)
            drop(v2_nz2)
            nand_m = mask_low4(un(both_nz2, (1, 0, 0)))
            drop(both_nz2)
            imp_bit = keep(imp_m, k1)
            drop(imp_m)
            nand_bit = keep(nand_m, k1)
            drop(nand_m)
            res_imp = oradd(k48, imp_bit)
            drop(imp_bit)
            res_nand = oradd(k48, nand_bit)
            drop(nand_bit)
            sc_ib.keep(res_imp, res_nand)

        m_imp = eq_const_sum(op_r2, k6, k2)     # 'I' = 73, -73 mod 81 = 8 = 6 + 2
        k_imp = keep(res_imp, m_imp)
        drop(res_imp)
        drop(m_imp)
        out_r = oradd_consume(out_r, k_imp)

        m_nand = eq_const_sum(op_r2, k14, k1)   # 'B' = 66, -66 mod 81 = 15 = 14 + 1
        k_nand = keep(res_nand, m_nand)
        drop(res_nand)
        drop(m_nand)
        out_r = oradd_consume(out_r, k_nand)

        with sa.scope("nor_nif_logic") as sc_ry:
            v1_z3 = eq_const(v1_r, k33)
            v2_z3 = eq_const(v2_r, k33)
            nor_m = keep(v1_z3, v2_z3)
            v1_nz3 = mask_low4(un(v1_z3, (1, 0, 0)))
            drop(v1_z3)
            nif_m = keep(v1_nz3, v2_z3)
            drop(v1_nz3)
            drop(v2_z3)
            nor_bit = keep(nor_m, k1)
            drop(nor_m)
            nif_bit = keep(nif_m, k1)
            drop(nif_m)
            res_nor = oradd(k48, nor_bit)
            drop(nor_bit)
            res_nif = oradd(k48, nif_bit)
            drop(nif_bit)
            sc_ry.keep(res_nor, res_nif)

        m_nor = eq_const(op_r2, k80)            # 'R' = 82, -82 mod 81 = 80
        k_nor = keep(res_nor, m_nor)
        drop(res_nor)
        drop(m_nor)
        out_r = oradd_consume(out_r, k_nor)

        m_nif = eq_const_sum(op_r2, k38, k35)   # 'Y' = 89, -89 mod 81 = 73 = 38 + 35
        k_nif = keep(res_nif, m_nif)
        drop(res_nif)
        drop(m_nif)
        out_r = oradd_consume(out_r, k_nif)

        with sa.scope("cimp_cnif_logic") as sc_wz:
            v1_z4 = eq_const(v1_r, k33)
            v2_z4 = eq_const(v2_r, k33)
            v2_nz4 = mask_low4(un(v2_z4, (1, 0, 0)))
            drop(v2_z4)
            cnif_m = keep(v1_z4, v2_nz4)
            drop(v1_z4)
            drop(v2_nz4)
            cimp_m = mask_low4(un(cnif_m, (1, 0, 0)))
            cimp_bit = keep(cimp_m, k1)
            drop(cimp_m)
            cnif_bit = keep(cnif_m, k1)
            drop(cnif_m)
            res_cimp = oradd(k48, cimp_bit)
            drop(cimp_bit)
            res_cnif = oradd(k48, cnif_bit)
            drop(cnif_bit)
            sc_wz.keep(res_cimp, res_cnif)

        m_cimp = eq_const_sum(op_r2, k48, k27)  # 'W' = 87, -87 mod 81 = 75 = 48 + 27
        k_cimp = keep(res_cimp, m_cimp)
        drop(res_cimp)
        drop(m_cimp)
        out_r = oradd_consume(out_r, k_cimp)

        m_cnif = eq_const_sum(op_r2, k36, k36)  # 'Z' = 90, -90 mod 81 = 72 = 36 + 36
        k_cnif = keep(res_cnif, m_cnif)
        drop(res_cnif)
        drop(m_cnif)
        out_r = oradd_consume(out_r, k_cnif)

        with sa.scope("sat_add_sub") as sc_su:
            # S: saturating add min('9', v1 + (v2 - '0'))
            v2_d = mask_low4(add_in_loop(v2_r, k33, rounds))
            raw_sum = mask_low4(add_in_loop(v1_r, v2_d, rounds))
            drop(v2_d)
            sum_m58 = mask_low4(add_in_loop(raw_sum, k23, rounds))
            le9 = broadcast_t3_is2(sum_m58)
            gt9 = mask_low4(un(le9, (1, 0, 0)))
            drop(le9)
            k57_r = mask_low4(add_in_loop(k39, k18, rounds))
            res_sat_add = mux_select(gt9, k57_r, raw_sum)
            drop(gt9)
            drop(k57_r)
            drop(raw_sum)
            m_sat_add = eq_const(op_r2, k79)            # 'S' = 83, -83 mod 81 = 79
            out_r = oradd_consume(out_r, keep(res_sat_add, m_sat_add))
            drop(res_sat_add)
            drop(m_sat_add)

            # U: saturating sub max('0', v1 - (v2 - '0')); V: mod-10 sub '0' + (v1 - v2) % 10
            v2_inv_u = un(v2_r, (2, 1, 0))
            v2_neg_u = mask_low4(add_in_loop(v2_inv_u, k1, rounds))
            drop(v2_inv_u)
            diff_u = mask_low4(add_in_loop(v1_r, v2_neg_u, rounds))
            drop(v2_neg_u)
            lt_u = broadcast_t3_is2(copy(diff_u))
            ge_u = mask_low4(un(lt_u, (1, 0, 0)))
            pos_diff = keep(diff_u, ge_u)
            drop(ge_u)

            k10_r = mask_low4(add_in_loop(k13, k78, rounds))
            add10 = keep(k10_r, lt_u)
            drop(k10_r)
            drop(lt_u)
            q_diff = mask_low4(add_in_loop(diff_u, add10, rounds))
            drop(diff_u)
            drop(add10)

            res_sat_sub = mask_low4(add_in_loop(k48, pos_diff, rounds))
            drop(pos_diff)
            res_mod10_sub = mask_low4(add_in_loop(k48, q_diff, rounds))
            drop(q_diff)
            sc_su.keep(out_r, res_sat_sub, res_mod10_sub)

        m_sat_sub = eq_const_sum(op_r2, k42, k35)   # 'U' = 85, -85 mod 81 = 77 = 42 + 35
        k_sat_sub = keep(res_sat_sub, m_sat_sub)
        drop(res_sat_sub)
        drop(m_sat_sub)
        out_r = oradd_consume(out_r, k_sat_sub)

        m_mod10_sub = eq_const_sum(op_r2, k38, k38) # 'V' = 86, -86 mod 81 = 76 = 38 + 38
        k_mod10_sub = keep(res_mod10_sub, m_mod10_sub)
        drop(res_mod10_sub)
        drop(m_mod10_sub)
        out_r = oradd_consume(out_r, k_mod10_sub)

        with sa.scope("avg_floor_ceil") as sc_av:
            v1_d = mask_low4(add_in_loop(v1_r, k33, rounds))
            v2_d = mask_low4(add_in_loop(v2_r, k33, rounds))
            r_reg = mask_low4(add_in_loop(v1_d, v2_d, rounds))
            drop(v1_d)
            drop(v2_d)

            # J: mod-10 add '0' + ((v1-'0') + (v2-'0')) % 10 (consume immediately to keep peak low)
            k71_r = mask_low4(add_in_loop(k48, k23, rounds))
            r_m10 = mask_low4(add_in_loop(r_reg, k71_r, rounds))
            drop(k71_r)
            lt10_j = broadcast_t3_is2(copy(r_m10))
            j_mod10 = mux_select(lt10_j, r_reg, r_m10)
            drop(lt10_j)
            drop(r_m10)
            res_mod10_add = mask_low4(add_in_loop(j_mod10, k48, rounds))
            drop(j_mod10)
            m_mod10_add = eq_const_sum(op_r2, k6, k1)   # 'J' = 74, -74 mod 81 = 7 = 6 + 1
            out_r = oradd_consume(out_r, keep(res_mod10_add, m_mod10_add))
            drop(res_mod10_add)
            drop(m_mod10_add)

            q_reg = uniform(0)

            def avg_step(k_nw_pair: tuple[int, int] | int, k_qw_pair: tuple[int, int] | int) -> None:
                nonlocal r_reg, q_reg
                if isinstance(k_nw_pair, tuple):
                    k_nw = mask_low4(add_in_loop(k_nw_pair[0], k_nw_pair[1], rounds))
                    diff_av = mask_low4(add_in_loop(r_reg, k_nw, rounds))
                    drop(k_nw)
                else:
                    diff_av = mask_low4(add_in_loop(r_reg, k_nw_pair, rounds))
                lt_av = broadcast_t3_is2(copy(diff_av))
                ge_av = mask_low4(un(lt_av, (1, 0, 0)))
                drop(lt_av)
                pa_av = keep(diff_av, ge_av)
                drop(diff_av)
                not_ge_av = mask_low4(un(ge_av, (1, 0, 0)))
                pb_av = keep_consume_m(r_reg, not_ge_av)
                drop(r_reg)
                r_reg = oradd_consume(pa_av, pb_av)
                if isinstance(k_qw_pair, tuple):
                    k_qw = mask_low4(add_in_loop(k_qw_pair[0], k_qw_pair[1], rounds))
                    q_inc = keep(k_qw, ge_av)
                    drop(k_qw)
                else:
                    q_inc = keep(k_qw_pair, ge_av)
                drop(ge_av)
                q_new = mask_low4(add_in_loop(q_reg, q_inc, rounds))
                drop(q_reg)
                drop(q_inc)
                q_reg = q_new

            avg_step(k65, (k6, k2))
            avg_step((k40, k33), (k2, k2))
            avg_step((k78, k80), k2)
            avg_step(k79, k1)

            res_avgf = mask_low4(add_in_loop(q_reg, k48, rounds))
            q_ceil = mask_low4(add_in_loop(q_reg, r_reg, rounds))
            drop(q_reg)
            drop(r_reg)
            res_avgh = mask_low4(add_in_loop(q_ceil, k48, rounds))
            drop(q_ceil)
            sc_av.keep(out_r, res_avgf, res_avgh)

        m_avgf = eq_const_sum(op_r2, k13, k79)     # 'F' = 70, -70 mod 81 = 11 = (13 + 79) % 81
        k_avgf = keep(res_avgf, m_avgf)
        drop(res_avgf)
        drop(m_avgf)
        out_r = oradd_consume(out_r, k_avgf)

        m_avgh = eq_const_sum(op_r2, k6, k3)       # 'H' = 72, -72 mod 81 = 9 = 6 + 3
        k_avgh = keep(res_avgh, m_avgh)
        drop(res_avgh)
        drop(m_avgh)
        out_r = oradd_consume(out_r, k_avgh)

        # Native neq (^), le (L), ge (G), min (m), max (M), and abs-diff (#) under StrictAlloc scope
        with sa.scope("min_max_abs_neq_lege") as sc_mm:
            m_neq = eq_const_sum(op_r2, k48, k20)  # '^' = 94, -94 mod 81 = 68 = 48 + 20
            m_le = eq_const_sum(op_r2, k3, k2)     # 'L' = 76, -76 mod 81 = 5 = 3 + 2

            v2_i2 = un(v2_r, (2, 1, 0))
            v2_n2 = mask_low4(add_in_loop(v2_i2, k1, rounds))
            drop(v2_i2)
            diff_mm = mask_low4(add_in_loop(v1_r, v2_n2, rounds))
            drop(v2_n2)

            eq_mm = is_zero4(diff_mm)
            neq_mm = mask_low4(un(eq_mm, (1, 0, 0)))
            neq_bit = keep(neq_mm, k1)
            drop(neq_mm)
            res_neq = oradd(k48, neq_bit)
            drop(neq_bit)
            k_neq = keep(res_neq, m_neq)
            drop(res_neq)
            drop(m_neq)
            out_r = oradd_consume(out_r, k_neq)

            lt_mm = broadcast_t3_is2(diff_mm)
            # L (<=): eq_mm | lt_mm
            le_mm = oradd(eq_mm, lt_mm)
            drop(eq_mm)
            le_bit = keep(le_mm, k1)
            drop(le_mm)
            res_le = oradd(k48, le_bit)
            drop(le_bit)
            k_le = keep(res_le, m_le)
            drop(res_le)
            drop(m_le)
            out_r = oradd_consume(out_r, k_le)

            not_lt_mm = mask_low4(un(lt_mm, (1, 0, 0)))
            res_min = oradd_consume(keep(v1_r, lt_mm), keep(v2_r, not_lt_mm))
            res_max = oradd_consume(keep(v2_r, lt_mm), keep(v1_r, not_lt_mm))
            drop(lt_mm)

            # G (>=): not_lt_mm
            ge_bit = keep(not_lt_mm, k1)
            drop(not_lt_mm)
            res_ge = oradd(k48, ge_bit)
            drop(ge_bit)
            sc_mm.keep(out_r, res_min, res_max, res_ge)

        drop(v2_r)
        m_ge = eq_const_sum(op_r2, k13, k78)   # 'G' = 71, -71 mod 81 = 10 = (13 + 78) % 81
        k_ge = keep(res_ge, m_ge)
        drop(res_ge)
        drop(m_ge)
        out_r = oradd_consume(out_r, k_ge)
        with sa.scope("abs_diff_digits") as sc_abs:
            min_inv = un(res_min, (2, 1, 0))
            min_neg = mask_low4(add_in_loop(min_inv, k1, rounds))
            drop(min_inv)
            abs_d = mask_low4(add_in_loop(res_max, min_neg, rounds))
            drop(min_neg)
            res_abs = mask_low4(add_in_loop(abs_d, k48, rounds))
            drop(abs_d)
            sc_abs.keep(res_abs)

        m_min = eq_const_sum(op_r2, k50, k3)   # 'm' = 109, -109 mod 81 = 53 = 50 + 3
        k_min = keep(res_min, m_min)
        drop(res_min)
        drop(m_min)
        out_r = oradd_consume(out_r, k_min)

        m_max = eq_const_sum(op_r2, k3, k1)    # 'M' = 77, -77 mod 81 = 4 = 3 + 1
        k_max = keep(res_max, m_max)
        drop(res_max)
        drop(m_max)
        out_r = oradd_consume(out_r, k_max)

        m_abs = eq_const_sum(op_r2, k33, k13)  # '#' = 35, -35 mod 81 = 46 = 33 + 13
        drop(op_r2)
        k_abs = keep(res_abs, m_abs)
        drop(res_abs)
        drop(m_abs)
        out_r = oradd_consume(out_r, k_abs)
        return out_r

    # ── Read input byte & process sequentially ────────────────────────────────
    ch_reg = copy(ch_reg_slot)

    # 1. Handle '(' -> push (sp += 1, init new frame op=0, ac=0)
    m_open = eq_const(ch_reg, k41)
    sp_inc = mask_low4(add_in_loop(sp_reg, k1, rounds))
    mux_update(sp_reg, sp_inc, m_open)
    drop(sp_inc)
    for i, k_neg in enumerate(k_slot_neg):
        m_slot = eq_const(sp_reg, k_neg)
        wr_init = keep(m_open, m_slot)
        drop(m_slot)
        z_reg = uniform(0)
        mux_update(op_regs[i], z_reg, wr_init)
        mux_update(ac_regs[i], z_reg, wr_init)
        drop(z_reg)
        drop(wr_init)
    drop(m_open)

    # 2. Handle operator (when op_regs[sp-1] == 0)
    # Snapshot whether active frame already had an operator BEFORE Section 2 writes op_regs[i].
    op_was_set = uniform(0)
    m_bin_op = fold_eq_any(ch_reg, (k38, k36, k39, k20, k21, k19, k80, k79))
    ch_p33 = mask_low4(add_in_loop(ch_reg, k33, rounds))
    m_bin_op = oradd_consume(m_bin_op, fold_eq_any(ch_p33, (k1, k13)))
    drop(ch_p33)
    ch_p38 = mask_low4(add_in_loop(ch_reg, k38, rounds))
    m_bin_op = oradd_consume(m_bin_op, fold_eq_any(ch_p38, (k6, k36, k35, k38)))
    drop(ch_p38)
    ch_p3 = mask_low4(add_in_loop(ch_reg, k3, rounds))
    m_bin_op = oradd_consume(m_bin_op, fold_eq_any(ch_p3, (k1, k2)))
    drop(ch_p3)
    ch_p48 = mask_low4(add_in_loop(ch_reg, k48, rounds))
    m_bin_op = oradd_consume(m_bin_op, fold_eq_any(ch_p48, (k20, k27)))
    drop(ch_p48)
    ch_p13 = mask_low4(add_in_loop(ch_reg, k13, rounds))
    m_bin_op = oradd_consume(m_bin_op, fold_eq_any(ch_p13, (k78, k80, k79)))
    drop(ch_p13)
    ch_p6 = mask_low4(add_in_loop(ch_reg, k6, rounds))
    m_bin_op = oradd_consume(m_bin_op, fold_eq_any(ch_p6, (k2, k3, k1)))
    drop(ch_p6)
    m_bin_op = oradd_consume(m_bin_op, eq_const_sum(ch_reg, k50, k3))
    m_bin_op = oradd_consume(m_bin_op, eq_const_sum(ch_reg, k14, k1))
    m_bin_op = oradd_consume(m_bin_op, eq_const_sum(ch_reg, k36, k36))
    m_bin_op = oradd_consume(m_bin_op, eq_const_sum(ch_reg, k42, k35))
    m_kw_op = fold_eq_any(
        ch_reg,
        (k18, k47, k13, k14, k63, k65, k62, k16, k2, k3, k1, k6, k78),
    )
    m_any_op = oradd_consume(copy(m_bin_op), m_kw_op)
    for i, k_neg in enumerate(k_slot_neg):
        m_slot = eq_const(sp_reg, k_neg)
        m_op_slot = keep(m_any_op, m_slot)
        op_z = is_zero4(op_regs[i])
        not_op_z = mask_low4(un(op_z, (1, 0, 0)))
        slot_was_set = keep(not_op_z, m_slot)
        drop(not_op_z)
        drop(m_slot)
        nxt_ows = oradd(op_was_set, slot_was_set)
        drop(op_was_set)
        drop(slot_was_set)
        op_was_set = nxt_ows
        wr_op = keep(m_op_slot, op_z)
        drop(m_op_slot)
        drop(op_z)
        mux_update(op_regs[i], ch_reg, wr_op)
        drop(wr_op)
    drop(m_any_op)

    # 3. Handle argument atoms
    ch_m48 = mask_low4(add_in_loop(ch_reg, k33, rounds))
    ch_ge48 = mask_low4(un(broadcast_t3_is2(ch_m48), (1, 0, 0)))
    ch_m58 = mask_low4(add_in_loop(ch_reg, k23, rounds))
    ch_lt58 = broadcast_t3_is2(ch_m58)
    m_digit = keep(ch_ge48, ch_lt58)
    drop(ch_ge48)
    drop(ch_lt58)

    m_sym = fold_eq_any(ch_reg, (k35, k67))
    m_atom_1 = oradd(m_digit, m_sym)
    drop(m_digit)
    drop(m_sym)

    m_base_arg = oradd_consume(m_atom_1, m_bin_op)

    m_x = eq_const(ch_reg, k42)
    val_x = mux_select(m_x, var_x, ch_reg)
    m_p = eq_const(ch_reg, k50)
    val_p = mux_select(m_p, var_p, val_x)
    drop(val_x)
    m_xp = oradd(m_x, m_p)
    drop(m_x)
    drop(m_p)

    m_ans = eq_const(ch_reg, k48)
    val_reg = mux_select(m_ans, ans_reg, val_p)
    drop(val_p)
    drop(ch_reg)

    m_atom_2 = oradd(m_xp, m_ans)
    drop(m_xp)
    drop(m_ans)
    m_any_arg = oradd(m_base_arg, m_atom_2)
    drop(m_base_arg)
    drop(m_atom_2)

    m_any_arg_ready = keep(m_any_arg, op_was_set)
    drop(m_any_arg)
    drop(op_was_set)

    for i, k_neg in enumerate(k_slot_neg):
        ac_z = is_zero4(ac_regs[i])
        is_set_op = eq_const(op_regs[i], k47)
        use_lit = keep(is_set_op, ac_z)
        drop(is_set_op)
        arg_v1 = mux_select(use_lit, ch_reg_slot, val_reg)
        drop(use_lit)

        m_slot = eq_const(sp_reg, k_neg)
        m_arg_slot = keep(m_any_arg_ready, m_slot)
        drop(m_slot)
        wr_v1 = keep(m_arg_slot, ac_z)
        drop(ac_z)
        mux_update(v1_regs[i], arg_v1, wr_v1)
        drop(arg_v1)

        ac_1 = eq_const(ac_regs[i], k80)
        wr_v2 = keep(m_arg_slot, ac_1)
        drop(ac_1)
        drop(m_arg_slot)
        mux_update(v2_regs[i], val_reg, wr_v2)
        wr_ac = oradd(wr_v1, wr_v2)
        drop(wr_v1)
        drop(wr_v2)
        ac_inc = mask_low4(add_in_loop(ac_regs[i], k1, rounds))
        mux_update(ac_regs[i], ac_inc, wr_ac)
        drop(ac_inc)
        drop(wr_ac)

    drop(m_any_arg_ready)
    drop(val_reg)

    # 4. Handle ')' -> read top frame, evaluate, pop, emit or push to parent
    cur_op = uniform(0)
    cur_v1 = uniform(0)
    cur_v2 = uniform(0)
    for i, k_neg in enumerate(k_slot_neg):
        m_slot = eq_const(sp_reg, k_neg)
        t_op = keep(op_regs[i], m_slot)
        new_op = oradd(cur_op, t_op)
        drop(cur_op)
        drop(t_op)
        cur_op = new_op

        t_v1 = keep(v1_regs[i], m_slot)
        new_v1 = oradd(cur_v1, t_v1)
        drop(cur_v1)
        drop(t_v1)
        cur_v1 = new_v1

        t_v2 = keep(v2_regs[i], m_slot)
        drop(m_slot)
        new_v2 = oradd(cur_v2, t_v2)
        drop(cur_v2)
        drop(t_v2)
        cur_v2 = new_v2

    # 4a. Evaluate binary ops + user fn Call (C a b) via shared eval_binop_regs
    m_call = eq_const(cur_op, k14)
    is_dot = eq_const(fn_k_reg, k35)
    fn_arg2 = mux_select(is_dot, cur_v2, fn_k_reg)
    drop(is_dot)
    eff_b = mux_select(m_call, fn_arg2, cur_v2)
    drop(fn_arg2)
    drop(m_call)

    def _get_eff_op() -> int:
        mc = eq_const(cur_op, k14)
        eo = mux_select(mc, fn_op_reg, cur_op)
        drop(mc)
        return eo

    bin_res = eval_binop_regs(cur_v1, eff_b, _get_eff_op)
    eval_res = bin_res

    def acc_eval(part: int) -> None:
        nonlocal eval_res
        nxt = oradd(eval_res, part)
        drop(eval_res)
        drop(part)
        eval_res = nxt

    # 4b. Evaluate (? cond val) -> return val if cond != '0' else '0'
    m_if = eq_const(cur_op, k18)
    c_is0 = eq_const(cur_v1, k33)
    c_nz = mask_low4(un(c_is0, (1, 0, 0)))
    drop(c_is0)
    if_val = mux_select(c_nz, cur_v2, k48)
    drop(c_nz)
    res_if = keep(if_val, m_if)
    drop(if_val)
    drop(m_if)
    acc_eval(res_if)

    m_close = eq_const(ch_reg_slot, k40)

    # Also track raw token in v1_regs/v2_regs? No, cur_v1 only needs to distinguish x/p/q on (s var val)
    # Wait: if (s p 5), var_p was initialized to '0' (48), so cur_v1 holds the VALUE of p, not ord('p')!
    # We must store raw token in tok1_regs? No — even simpler: we don't have extra regs for tok1_regs,
    # UNLESS (s ...) uses `var_x`, `var_p`, `var_q` ONLY when we know which var was named, OR we track
    # the 2-trit var selector in `tok_regs[STACK_DEPTH]`!
    # Actually let's check: instead of `(s x v)` colliding with value of x, in H54 we can use
    # `tok_regs`? Wait: if (s x 5) runs when x=='0', cur_v1=='0', NOT 'x'!
    # Let's add `tok1_regs`? No, that's 3 regs. What if `s` has 3 distinct ops: `(s x v)` vs `(S p v)` vs...
    # Wait: in Lisp, `(s x 5)` is `s` with first arg `'x'`/`'p'`/`'q'`. If we store `raw_v1_regs`? No, we only have 2 regs!
    # Wait: if we instead store `var_id` (0=x, 1=p, 2=q) in ONE 2-bit register? Even simpler:
    # `(s var val)`: when `ch_reg` is `'x'`/`'p'`/`'q'` AND `ac == 0` AND `op == 's'`, we don't even have to guess —
    # OR even cleaner: `(x val)` / `(p val)` / `(q val)`? No, `(s x v)(s p v)(s q v)` is standard!
    # Wait: why would `cur_v1` hold `var_p` when `(s p 5)` runs? Because Section 3 resolved `'p'` to `var_p`!
    # If Section 3 ALSO skips variable-value resolution when `op_regs[i] == 's'` (`k47`), then `v1_regs[i]`
    # receives the literal `'x'` / `'p'` / `'q'`! Let's check: in `(s x (+ 2 3))`, `ac == 0` gets `'x'` literally!
    # And in `(+ x 3)`, `op_regs[i] == '+' != 's'`, so `x` resolves to `var_x`!
    # Brilliant! Zero extra registers needed!
    # 4c. Evaluate (s var v)
    m_set = eq_const(cur_op, k47)
    wr_set = keep(m_close, m_set)
    res_set = keep(cur_v2, m_set)
    drop(m_set)
    acc_eval(res_set)

    m_var_p = eq_const(cur_v1, k50)
    wr_sp = keep(wr_set, m_var_p)
    drop(m_var_p)
    mux_update(var_p, cur_v2, wr_sp)
    drop(wr_sp)

    m_var_x = eq_const(cur_v1, k42)
    wr_sx = keep(wr_set, m_var_x)
    drop(m_var_x)
    drop(wr_set)
    mux_update(var_x, cur_v2, wr_sx)
    drop(wr_sx)

    # 4d. Evaluate (P v _) push, (K _ _) pop, (T _ _) top on explicit data stack
    dsp_0 = is_zero4(dsp_reg)
    top_0 = keep(k48, dsp_0)
    dsp_1 = eq_const(dsp_reg, k80)
    top_1 = keep(dstk_regs[0], dsp_1)
    top_01 = oradd(top_0, top_1)
    drop(top_0)
    drop(top_1)

    dsp_2 = eq_const(dsp_reg, k79)
    top_2 = keep(dstk_regs[1], dsp_2)
    drop(dsp_2)
    top_val = oradd(top_01, top_2)
    drop(top_01)
    drop(top_2)

    m_pop = eq_const(cur_op, k6)
    m_top = eq_const(cur_op, k78)
    m_kt = oradd(m_pop, m_top)
    drop(m_top)
    acc_eval(keep(top_val, m_kt))
    drop(top_val)
    drop(m_kt)

    wr_pop = keep(m_close, m_pop)
    drop(m_pop)
    dsp_nz = mask_low4(un(dsp_0, (1, 0, 0)))
    do_dec = keep(wr_pop, dsp_nz)
    drop(wr_pop)
    drop(dsp_nz)
    dsp_dec = mask_low4(add_in_loop(dsp_reg, k80, rounds))
    mux_update(dsp_reg, dsp_dec, do_dec)
    drop(dsp_dec)
    drop(do_dec)

    m_push = eq_const(cur_op, k1)
    acc_eval(keep(cur_v1, m_push))
    wr_push = keep(m_close, m_push)
    drop(m_push)
    wr_p0 = keep(wr_push, dsp_0)
    mux_update(dstk_regs[0], cur_v1, wr_p0)
    drop(wr_p0)
    wr_p1 = keep(wr_push, dsp_1)
    mux_update(dstk_regs[1], cur_v1, wr_p1)
    drop(wr_p1)

    dsp_lt2 = oradd(dsp_0, dsp_1)
    drop(dsp_0)
    drop(dsp_1)
    do_inc = keep(wr_push, dsp_lt2)
    drop(wr_push)
    drop(dsp_lt2)
    dsp_inc = mask_low4(add_in_loop(dsp_reg, k1, rounds))
    mux_update(dsp_reg, dsp_inc, do_inc)
    drop(dsp_inc)
    drop(do_inc)

    # 4f. Evaluate (D op k)
    m_def = eq_const(cur_op, k13)
    wr_def = keep(m_close, m_def)
    mux_update(fn_op_reg, cur_v1, wr_def)
    mux_update(fn_k_reg, cur_v2, wr_def)
    drop(wr_def)
    res_def = keep(cur_v2, m_def)
    drop(m_def)
    acc_eval(res_def)

    # 4g. Evaluate (c a b), (a p _), (d p _) + 4h. Logic (A a b), (O a b), (N a _)
    car_acc = uniform(0)
    cdr_acc = uniform(0)
    for ca_r, cd_r, k_i in zip(car_regs, cdr_regs, k_cons_idx):
        m_read_c = eq_const(cur_v1, k_i)
        ca_term = keep(ca_r, m_read_c)
        nxt_ca = oradd(car_acc, ca_term)
        drop(car_acc)
        drop(ca_term)
        car_acc = nxt_ca

        cd_term = keep(cd_r, m_read_c)
        drop(m_read_c)
        nxt_cd = oradd(cdr_acc, cd_term)
        drop(cdr_acc)
        drop(cd_term)
        cdr_acc = nxt_cd

    m_car = eq_const(cur_op, k65)
    res_car = keep(car_acc, m_car)
    drop(car_acc)
    drop(m_car)
    acc_eval(res_car)

    m_cdr = eq_const(cur_op, k62)
    res_cdr = keep(cdr_acc, m_cdr)
    drop(cdr_acc)
    drop(m_cdr)
    acc_eval(res_cdr)

    m_cons = eq_const(cur_op, k63)
    wr_cons = keep(m_close, m_cons)
    for ca_r, cd_r, k_i in zip(car_regs, cdr_regs, k_cons_idx):
        m_hp = eq_const(hp_reg, k_i)
        wr_i = keep(wr_cons, m_hp)
        drop(m_hp)
        mux_update(ca_r, cur_v1, wr_i)
        mux_update(cd_r, cur_v2, wr_i)
        drop(wr_i)

    res_cons = keep(hp_reg, m_cons)
    drop(m_cons)
    acc_eval(res_cons)

    hp_next = mask_low4(add_in_loop(hp_reg, k1, rounds))
    mux_update(hp_reg, hp_next, wr_cons)
    drop(hp_next)
    drop(wr_cons)

    # 4h. Logic ops: (A a b), (O a b), (N a _)
    a_is0 = eq_const(cur_v1, k33)
    drop(cur_v1)
    a_nz = mask_low4(un(a_is0, (1, 0, 0)))
    b_is0 = eq_const(cur_v2, k33)
    drop(cur_v2)
    b_nz = mask_low4(un(b_is0, (1, 0, 0)))
    drop(b_is0)

    and_both = keep(a_nz, b_nz)
    and_bit = keep(and_both, k1)
    drop(and_both)
    or_raw = mask_low4(un(oradd(a_nz, b_nz), (0, 1, 1)))
    or_bit = keep(or_raw, k1)
    drop(or_raw)
    drop(a_nz)
    drop(b_nz)
    not_bit = keep(a_is0, k1)
    drop(a_is0)

    and_char = oradd(k48, and_bit)
    drop(and_bit)
    m_and = eq_const(cur_op, k16)
    acc_eval(keep(and_char, m_and))
    drop(and_char)
    drop(m_and)

    or_char = oradd(k48, or_bit)
    drop(or_bit)
    m_or = eq_const(cur_op, k2)
    acc_eval(keep(or_char, m_or))
    drop(or_char)
    drop(m_or)

    not_char = oradd(k48, not_bit)
    drop(not_bit)
    m_not = eq_const(cur_op, k3)
    drop(cur_op)
    acc_eval(keep(not_char, m_not))
    drop(not_char)
    drop(m_not)

    # Pop sp_reg when m_close
    sp_dec = mask_low4(add_in_loop(sp_reg, k80, rounds))
    mux_update(sp_reg, sp_dec, m_close)
    drop(sp_dec)

    # Top-level close -> update ANS & emit; nested close -> push into parent frame
    sp_is0 = is_zero4(sp_reg)
    do_emit = keep(m_close, sp_is0)
    not_sp0 = mask_low4(un(sp_is0, (1, 0, 0)))
    drop(sp_is0)
    do_push_parent = keep(m_close, not_sp0)
    drop(not_sp0)
    drop(m_close)

    mux_update(ans_reg, eval_res, do_emit)
    emit_bit = keep(do_emit, k1)
    drop(do_emit)
    copy(emit_bit, emit_flag_reg)
    drop(emit_bit)
    copy(eval_res, out_char_reg)

    for i, k_neg in enumerate(k_slot_neg):
        m_slot = eq_const(sp_reg, k_neg)
        m_p = keep(do_push_parent, m_slot)
        drop(m_slot)
        ac_z = is_zero4(ac_regs[i])
        wr_v1 = keep(m_p, ac_z)
        drop(ac_z)
        ac_1 = eq_const(ac_regs[i], k80)
        wr_v2 = keep(m_p, ac_1)
        drop(ac_1)
        drop(m_p)
        mux_update(v1_regs[i], eval_res, wr_v1)
        mux_update(v2_regs[i], eval_res, wr_v2)
        wr_ac = oradd(wr_v1, wr_v2)
        drop(wr_v1)
        drop(wr_v2)
        ac_inc = mask_low4(add_in_loop(ac_regs[i], k1, rounds))
        mux_update(ac_regs[i], ac_inc, wr_ac)
        drop(ac_inc)
        drop(wr_ac)
    drop(do_push_parent)
    drop(eval_res)

    # Reset input registers and load out_char_reg into A before branching
    reset(tmp_copy, 1)
    reset(ch_reg_slot, 1)
    load(out_char_reg)

    # Conditional branch on emit_flag_reg (0 -> skip_tgt; 1 -> emit_tgt)
    move_any(emit_flag_reg - LAP)
    laps.lap += 1
    dispatch2 = pair("move", laps.lap)
    branch_laps = 7
    while not (memory.free(branch_laps * LAP) and memory.free(branch_laps * LAP + 1)):
        branch_laps += 1
    laps.lap += branch_laps
    table_move2 = pair("move", laps.lap)
    branch_table = table_move2 - dispatch2
    memory.claim(branch_table + 0, p["skip_tgt"], "branch_skip")
    memory.claim(branch_table + 1, p["emit_tgt"], "branch_emit")
    jump_c = table_move2 + PAIR_GAP + 1

    def make_tail(ptr_key: str, prev_end: int, emit_out: bool) -> int:
        b_start = _seed_align(prev_end + 1)
        for lag in (0, PAIR_GAP):
            addr = p[ptr_key] + 5 - lag
            memory.claim(addr, byte_seed(b_start)[0], "seed")
            constants.append((addr, b_start))
        laps.off = p[ptr_key] + 5 - b_start
        laps.lap = (b_start - base) // LAP
        if position(laps.lap, "output") <= b_start:
            laps.lap += 1
        if emit_out:
            last_p = position(laps.lap, "output")
            if last_p <= b_start:
                laps.lap += 1
            put("output", b_start)
            laps.lap += 1
        lap = laps.lap
        while True:
            at = position(lap, "move")
            slot = laps.off + at
            if (
                0 <= slot - PAIR_GAP
                and slot + PAIR_GAP < far
                and memory.fits(slot, p["P"])
                and memory.fits(slot - PAIR_GAP, p["P"])
                and memory.fits(slot + PAIR_GAP, p["P"])
            ):
                break
            lap += 1
            if lap > laps.lap + 1000:
                raise Conflict("no room for parity-invariant tail move")
        memory.claim(slot, p["P"])
        memory.claim(slot - PAIR_GAP, p["P"])
        memory.claim(slot + PAIR_GAP, p["P"])
        pair("move", lap)
        laps.off = p["P"] - at
        laps.lap = lap
        return at + 22 + PAIR_GAP + 1 + p["slack"]

    jump_b_skip = make_tail("skip_tgt", jump_c, emit_out=False)
    jump_b_emit = make_tail("emit_tgt", jump_b_skip, emit_out=True)

    scratch_guard: set[int] = set()

    def scratch(s: int, guard_next: bool = False) -> int:
        for address in range(33, 127):
            if address in scratch_guard:
                continue
            if all(memory.free(address + i) for i in range(2)):
                memory.claim(address, s, "scratch")
                if guard_next:
                    scratch_guard.add(address + 1)
                return address
        raise Conflict("no room for a prologue cell")

    code = bootstrap(memory, far=far)
    disk_seeds: dict[int, tuple[int, str]] = {}
    for address, value in constants:
        rot_times = byte_seed(value)[1]
        if rot_times > 0:
            disk_seeds[address] = memory.cells[address]
        code.at(address, "rotate", rot_times)
        if rot_times > 0:
            memory.cells[address] = (value, "seed_ready")
    s26 = scratch(26, guard_next=True)
    s80 = scratch(80, guard_next=True)
    s1, c125, c121, temp = (scratch(s) for s in (26, 125, 121, 0))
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
    code.at(zero_p, "rotate")
    code.at(tmp_copy, "crazy")
    code.at(zero_p, "rotate")
    code.at(ch_reg_slot, "crazy")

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

    end = jump_b_emit
    patches: dict[int, int] = {}
    for address, (value, _) in memory.cells.items():
        if address in disk_seeds:
            value = disk_seeds[address][0]
        if address > end:
            raise Conflict("data beyond the code")
        patches[address] = value
    for name, at in pairs:
        for offset, first in ((0, True), (PAIR_GAP, False)):
            pos = at + offset
            if pos in patches:
                raise Conflict("loop cells overlap")
            patches[pos] = pair_cell(name, pos, first)
    for at in (jump_a, jump_b_emit, jump_b_skip, jump_c):
        if at in patches:
            raise Conflict("jump overlaps")
        patches[at] = jump_cell(at)
    return LispV19Repl(
        end=end,
        far=far,
        patches=patches,
        cells={
            "SP": sp_reg,
            "DSP": dsp_reg,
            "X": var_x,
            "P_VAR": var_p,
            "ANS": ans_reg,
            "HP": hp_reg,
            "EMIT": emit_flag_reg,
            "OUT": out_char_reg,
            "halt": halt_at,
            "landing": landing,
        },
        alloc_summary=sa.summary(),
    )
