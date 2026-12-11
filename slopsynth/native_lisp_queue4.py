"""H81: Re-executable fixed19 4-Slot Ring-Buffer Queue (FIFO) Mini-Lisp VM.

Maintains a 4-slot circular FIFO queue ``Q[0..3]`` (single ASCII digits
``'0'..'9'``, empty slots kept at ``'0'``), ``HEAD`` (``'0'..'3'``), ``TAIL``
(``'0'..'3'``), ``CNT`` (``'0'..'4'``), and ``ANS`` (``!``), compiled under
StrictAlloc with Zig 0.16 sparse image materialization (H71).

7-byte frames ``(op a b)`` (``!`` resolves to ``ANS`` on operand ``a``):

    (e v _) -> enqueue v at Q[TAIL]; if full (CNT==4) advances HEAD too; emit v
    (d _ _) -> dequeue Q[HEAD] (clears slot to '0'); emit dequeued or '0' if empty
    (f _ _) -> front/peek Q[HEAD] (or '0' if empty)
    (c _ _) -> count: emit CNT ('0'..'4')
    (r _ _) -> rotate front to back (when CNT > 0); emit new front
    (x _ _) -> clear queue (Q[0..3]=HEAD=TAIL=CNT='0'); emit '0'
    (S _ _) -> sum of active elements: emit '0' + sum(Q[i] - '0')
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

LOWERING = "fixed19-native-lisp-queue4-v1"
INIT_CHAR = ord("0")
Q_SIZE = 4
_PAD = tuple(padding(i) for i in range(94))

PARAMS = {
    "Y": 82, "W": 114, "U": 115, "V": 45, "C2": 125, "M80": 126,
    "table": 60, "eof": 51, "halt": 59, "slack": 3, "budget": 3600, "P": 68,
    "far": 90 * STEP,
}


def reference(stdin: bytes, initial: int = INIT_CHAR) -> bytes:
    """Expected stdout of the H81 4-slot ring-buffer FIFO queue VM."""
    q = [initial] * Q_SIZE
    head = 0
    tail = 0
    cnt = 0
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
        if op == ord("e"):
            q[tail] = v1 % 81
            tail = (tail + 1) % Q_SIZE
            if cnt == Q_SIZE:
                head = (head + 1) % Q_SIZE
            else:
                cnt += 1
            res = v1 % 81
        elif op == ord("d"):
            if cnt > 0:
                res = q[head]
                q[head] = initial
                head = (head + 1) % Q_SIZE
                cnt -= 1
            else:
                res = initial
        elif op == ord("f"):
            res = q[head] if cnt > 0 else initial
        elif op == ord("c"):
            res = 48 + cnt
        elif op == ord("r"):
            if cnt > 0:
                front = q[head]
                if cnt < Q_SIZE:
                    q[tail] = front
                    q[head] = initial
                head = (head + 1) % Q_SIZE
                tail = (tail + 1) % Q_SIZE
                res = q[head]
            else:
                res = initial
        elif op == ord("x"):
            q = [initial] * Q_SIZE
            head = 0
            tail = 0
            cnt = 0
            res = initial
        elif op == ord("S"):
            res = (48 + sum((c - 48) % 81 for c in q)) % 81
        else:
            res = 0
        ans = res & 0xFF
        out.append(ans)
        idx += 7
    return bytes(out)


@dataclass(frozen=True, slots=True)
class LispQueue4Repl:
    end: int
    far: int
    patches: dict[int, int]
    cells: dict[str, int]
    lowering: str = LOWERING
    alloc_summary: dict[str, int] = field(default_factory=dict)

    def write_image(self, out_path: Path, *, prefer_zig: bool = True) -> Path:
        return materialize_to_file(out_path, self.end, self.far, _PAD, self.patches, prefer_zig=prefer_zig)


def build_lisp_queue4(rounds: int = 3, params: dict[str, int] | None = None) -> LispQueue4Repl:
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
    k29 = claim_const(29, "k29")  # -52 mod 81 ('4')
    k30 = claim_const(30, "k30")  # -51 mod 81 ('3')
    k31 = claim_const(31, "k31")  # -50 mod 81 ('2')
    k32 = claim_const(32, "k32")  # -49 mod 81 ('1')
    k33 = claim_const(33, "k33")  # -48 mod 81 ('0')
    k42 = claim_const(42, "k42")  # -120 mod 81 ('x')
    k48 = claim_const(48, "k48")  # '0', -114 ('r'), -33 ('!')
    k60 = claim_const(60, "k60")  # -102 mod 81 ('f')
    k61 = claim_const(61, "k61")  # -101 mod 81 ('e')
    k62 = claim_const(62, "k62")  # -100 mod 81 ('d')
    k63 = claim_const(63, "k63")  # -99 mod 81 ('c')
    k79 = claim_const(79, "k79")  # -83 mod 81 ('S')
    k80 = claim_const(80, "k80")  # -1 mod 81
    k_idx = (k33, k32, k31, k30)

    reg_pool = [
        r
        for r in (*range(128, 150), *range(108, 124), *range(95, 108))
        if memory.free(r) and r not in reserved
    ]
    q_regs = [reg_pool.pop(0) for _ in range(Q_SIZE)]
    head_reg = reg_pool.pop(0)
    tail_reg = reg_pool.pop(0)
    cnt_reg = reg_pool.pop(0)
    ans_reg = reg_pool.pop(0)
    tmp_copy = reg_pool.pop(0)
    for i in range(Q_SIZE):
        memory.claim(q_regs[i], INIT_CHAR, f"q_{i}")
    memory.claim(head_reg, INIT_CHAR, "head_reg")
    memory.claim(tail_reg, INIT_CHAR, "tail_reg")
    memory.claim(cnt_reg, INIT_CHAR, "cnt_reg")
    memory.claim(ans_reg, INIT_CHAR, "ans_reg")
    memory.claim(tmp_copy, 0, "tmp_copy")
    for r in reg_pool:
        memory.claim(r, 0, f"reg_{r}")
    sa = StrictAlloc(reg_pool, reserved, strict=True)
    for perm_r in (*q_regs, head_reg, tail_reg, cnt_reg, ans_reg):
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

    def read_q(idx_reg: RegRef) -> RegRef:
        acc_v = uniform(0)
        for qr, ki in zip(q_regs, k_idx):
            mi = eq_const(idx_reg, ki)
            part = keep(qr, mi)
            drop(mi)
            nxt = oradd(acc_v, part)
            drop(acc_v)
            drop(part)
            acc_v = nxt
        return acc_v

    def inc_mod4(reg: RegRef) -> RegRef:
        is3 = eq_const(reg, k30)
        inc = mask_low4(add_in_loop(reg, k1, rounds))
        out = mux_select(is3, k48, inc)
        drop(is3)
        drop(inc)
        return out

    # Read 7-byte frame `(op a b)`
    op_reg = read_into(skip_before=0)
    a_tok = read_into(skip_before=1)
    last = position(laps.lap - 1, "crazy")
    last = put("input", last)  # space
    last = put("input", last)  # b
    put("input", last)         # ')'

    v1 = resolve_tok(a_tok)
    drop(a_tok)

    with sa.scope("queue4_eval") as sc_eval:
        m_enq = eq_const(op_reg, k61)   # 'e'
        m_deq = eq_const(op_reg, k62)   # 'd'
        m_frt = eq_const(op_reg, k60)   # 'f'
        m_cnt = eq_const(op_reg, k63)   # 'c'
        m_rot = eq_const(op_reg, k48)   # 'r'
        m_clr = eq_const(op_reg, k42)   # 'x'
        m_sum = eq_const(op_reg, k79)   # 'S'

        cnt_is0 = eq_const(cnt_reg, k33)
        cnt_nz = mask_low4(un(cnt_is0, (1, 0, 0)))
        cnt_is4 = eq_const(cnt_reg, k29)
        cnt_lt4 = mask_low4(un(cnt_is4, (1, 0, 0)))

        # Snapshot current front Q[HEAD] (or '0' if empty)
        raw_front = read_q(head_reg)
        old_front = mux_select(cnt_nz, raw_front, k48)
        drop(raw_front)

        # Effective triggers
        do_deq = keep(m_deq, cnt_nz)
        do_rot = keep(m_rot, cnt_nz)
        do_rot_move = keep(do_rot, cnt_lt4)  # only copy/clear slot when not full
        do_enq_adv_h = keep(m_enq, cnt_is4)
        do_enq_inc_c = keep(m_enq, cnt_lt4)

        # Update Q[0..3]:
        # - enqueue: Q[TAIL] := v1
        # - rotate (when cnt < 4): Q[TAIL] := old_front, Q[HEAD] := '0'
        # - dequeue (when cnt > 0): Q[HEAD] := '0'
        # - clear: Q[i] := '0'
        m_clr_head = oradd(do_deq, do_rot_move)
        for qr, ki in zip(q_regs, k_idx):
            at_t = eq_const(tail_reg, ki)
            at_h = eq_const(head_reg, ki)

            w_enq = keep(m_enq, at_t)
            mux_update(qr, v1, w_enq)
            drop(w_enq)

            w_rt = keep(do_rot_move, at_t)
            mux_update(qr, old_front, w_rt)
            drop(w_rt)

            w_zh = keep(m_clr_head, at_h)
            w_z = oradd(w_zh, m_clr)
            drop(w_zh)
            mux_update(qr, k48, w_z)
            drop(w_z)

            drop(at_t)
            drop(at_h)

        drop(m_clr_head)
        drop(do_rot_move)

        # Update HEAD, TAIL, CNT
        h_nxt = inc_mod4(head_reg)
        t_nxt = inc_mod4(tail_reg)
        c_inc = mask_low4(add_in_loop(cnt_reg, k1, rounds))
        c_dec = mask_low4(add_in_loop(cnt_reg, k80, rounds))

        adv_h_1 = oradd(do_deq, do_rot)
        adv_h = oradd(adv_h_1, do_enq_adv_h)
        drop(adv_h_1)
        mux_update(head_reg, h_nxt, adv_h)
        drop(adv_h)
        drop(h_nxt)

        adv_t = oradd(m_enq, do_rot)
        mux_update(tail_reg, t_nxt, adv_t)
        drop(adv_t)
        drop(t_nxt)

        mux_update(cnt_reg, c_inc, do_enq_inc_c)
        mux_update(cnt_reg, c_dec, do_deq)
        drop(c_inc)
        drop(c_dec)

        # Clear HEAD, TAIL, CNT on 'x'
        mux_update(head_reg, k48, m_clr)
        mux_update(tail_reg, k48, m_clr)
        mux_update(cnt_reg, k48, m_clr)

        # Post-update front (for rotate) and sum (for S)
        post_raw_front = read_q(head_reg)
        new_front = mux_select(cnt_nz, post_raw_front, k48)
        drop(post_raw_front)

        sum_acc = copy(q_regs[0])
        for qr in q_regs[1:]:
            di = mask_low4(add_in_loop(qr, k33, rounds))
            ns = mask_low4(add_in_loop(sum_acc, di, rounds))
            drop(di)
            drop(sum_acc)
            sum_acc = ns

        # Select output
        def acc_term(acc_r: RegRef, val_r: RegRef, mask_r: RegRef) -> RegRef:
            term = keep(val_r, mask_r)
            out = oradd(acc_r, term)
            drop(acc_r)
            drop(term)
            return out

        m_df = oradd(m_deq, m_frt)
        res = keep(v1, m_enq)
        res = acc_term(res, old_front, m_df)
        res = acc_term(res, cnt_reg, m_cnt)
        res = acc_term(res, new_front, m_rot)
        res = acc_term(res, k48, m_clr)
        res = acc_term(res, sum_acc, m_sum)

        for dm in (
            m_enq, m_deq, m_frt, m_cnt, m_rot, m_clr, m_sum, m_df,
            cnt_is0, cnt_nz, cnt_is4, cnt_lt4,
            do_deq, do_rot, do_enq_adv_h, do_enq_inc_c,
            old_front, new_front, sum_acc,
        ):
            drop(dm)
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

    return LispQueue4Repl(
        end=end,
        far=far,
        patches=patches,
        cells={"ANS": ans_reg, "Q0": q_regs[0], "HEAD": head_reg, "TAIL": tail_reg, "CNT": cnt_reg, "halt": halt_at, "landing": landing},
        alloc_summary=sa.summary(),
    )
