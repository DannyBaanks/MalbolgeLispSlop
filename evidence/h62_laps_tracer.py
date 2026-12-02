"""H62-B2 Laps Consistency Tracer.

Tracks laps.lap, laps.off, and claimed cells during eval_binop_regs
for V9-CLEAN vs V9-NODIV-CLEAN. Identifies invariant violations when
inserting divmod instruction sequences into the main pair stream.
"""
import sys, types, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

def build_traced(mod_name, filepath):
    src = open(filepath).read()

    src = src.replace(
        'def build_lisp_v9(',
        '_TRACE_EVENTS = []\n_TRACE_STACK = []\n\ndef build_lisp_v9(',
        1
    )

    # Instrument alloc/drop
    old_alloc = '''    def alloc() -> int:
        if not free_regs:
            raise IndexError("pop from empty list")
        r = free_regs.pop(0)
        _V9_LIVE[0] += 1
        if _V9_LIVE[0] > _V9_PEAK[0]:
            _V9_PEAK[0] = _V9_LIVE[0]
        return r'''
    new_alloc = '''    def alloc() -> int:
        if not free_regs:
            raise IndexError("pop from empty list")
        r = free_regs.pop(0)
        _V9_LIVE[0] += 1
        if _V9_LIVE[0] > _V9_PEAK[0]:
            _V9_PEAK[0] = _V9_LIVE[0]
        _TRACE_EVENTS.append(("alloc", r, _V9_LIVE[0], "?", tuple(free_regs)))
        return r'''
    assert old_alloc in src
    src = src.replace(old_alloc, new_alloc)

    old_drop = '''    def drop(r: int) -> None:
        free_regs.append(r)
        _V9_LIVE[0] -= 1'''
    new_drop = '''    def drop(r: int) -> None:
        _TRACE_EVENTS.append(("drop", r, _V9_LIVE[0] - 1, "?", tuple(free_regs)))
        free_regs.append(r)
        _V9_LIVE[0] -= 1'''
    assert old_drop in src
    src = src.replace(old_drop, new_drop)

    # Instrument laps state changes: record laps.lap and laps.off at
    # key points. We add a snapshot before and after eval_binop_regs.
    # Find eval_binop_regs and add snapshots.
    old_eval = '''    def eval_binop_regs(v1_r: int, v2_r: int, get_op: callable) -> int:'''
    new_eval = '''    def eval_binop_regs(v1_r: int, v2_r: int, get_op: callable) -> int:
        _TRACE_EVENTS.append(("eval_start", -1, _V9_LIVE[0], "eval_binop_regs", (laps.lap, laps.off, tuple(free_regs))))'''
    assert old_eval in src
    src = src.replace(old_eval, new_eval)

    # Add snapshot at end of eval_binop_regs (before return)
    # Find the last "return out_r" in eval_binop_regs
    # We need to find the return statement in eval_binop_regs
    # Let's add it before the final return
    old_ret = '''        out_r = oradd(acc4, k_gt)
        drop(acc4)
        drop(k_gt)
        return out_r'''
    new_ret = '''        out_r = oradd(acc4, k_gt)
        drop(acc4)
        drop(k_gt)
        _TRACE_EVENTS.append(("eval_end", -1, _V9_LIVE[0], "eval_binop_regs", (laps.lap, laps.off, tuple(free_regs))))
        return out_r'''
    if old_ret in src:
        src = src.replace(old_ret, new_ret)

    # Also track move_any and zero_and_access lap changes
    # Instrument move_any to record lap before/after
    old_move = '''        pair("move", lap)
        laps.off = pointer - at
        laps.lap = lap
        return at'''
    new_move = '''        pair("move", lap)
        _TRACE_EVENTS.append(("move_pair", at, _V9_LIVE[0], "move_any", (laps.lap, laps.off, pointer)))
        laps.off = pointer - at
        laps.lap = lap
        return at'''
    if old_move in src:
        src = src.replace(old_move, new_move)

    # Fix imports
    src = src.replace('from ._native_eval_add import', 'from slopsynth._native_eval_add import')
    src = src.replace('from .cycles import', 'from slopsynth.cycles import')
    src = src.replace('from .native_asm import', 'from slopsynth.native_asm import')
    src = src.replace('from .native_ir_loop import', 'from slopsynth.native_ir_loop import')

    mod = types.ModuleType(mod_name)
    mod.__file__ = filepath
    mod.__dict__['__name__'] = mod_name
    mod.__dict__['__package__'] = None
    mod.__dict__['__module__'] = mod_name
    sys.modules[mod_name] = mod
    exec(compile(src, mod_name + '.py', 'exec'), mod.__dict__)
    return mod

# Build both variants
mod_clean = build_traced('traced_laps_clean', os.path.join(ROOT, 'slopsynth/native_lisp_v9_clean.py'))
img_clean = mod_clean.build_lisp_v9(rounds=3)
events_clean = mod_clean._TRACE_EVENTS

mod_nodiv = build_traced('traced_laps_nodiv', os.path.join(ROOT, 'slopsynth/native_lisp_v9_nodiv_clean.py'))
img_nodiv = mod_nodiv.build_lisp_v9(rounds=3)
events_nodiv = mod_nodiv._TRACE_EVENTS

print(f"V9-CLEAN: {len(img_clean.image)} cells, {len(events_clean)} events")
print(f"V9-NODIV-CLEAN: {len(img_nodiv.image)} cells, {len(events_nodiv)} events")

# Compare eval_binop_regs snapshots
print("\n=== eval_binop_regs START snapshots (first 10) ===")
clean_starts = [e for e in events_clean if e[0] == "eval_start"]
nodiv_starts = [e for e in events_nodiv if e[0] == "eval_start"]
print(f"V9-CLEAN eval calls: {len(clean_starts)}")
print(f"V9-NODIV-CLEAN eval calls: {len(nodiv_starts)}")

for i in range(min(10, len(clean_starts), len(nodiv_starts))):
    c = clean_starts[i]
    n = nodiv_starts[i]
    print(f"  [{i}] CLEAN: lap={c[4][0]} off={c[4][1]} free={list(c[4][2])}")
    print(f"  [{i}] NODIV: lap={n[4][0]} off={n[4][1]} free={list(n[4][2])}")
    if c[4][0] != n[4][0] or c[4][1] != n[4][1]:
        print(f"       >>> LAPS STATE DIVERGES at call {i}")

print("\n=== eval_binop_regs END snapshots (first 10) ===")
clean_ends = [e for e in events_clean if e[0] == "eval_end"]
nodiv_ends = [e for e in events_nodiv if e[0] == "eval_end"]

for i in range(min(10, len(clean_ends), len(nodiv_ends))):
    c = clean_ends[i]
    n = nodiv_ends[i]
    print(f"  [{i}] CLEAN: lap={c[4][0]} off={c[4][1]} free={list(c[4][2])}")
    print(f"  [{i}] NODIV: lap={n[4][0]} off={n[4][1]} free={list(n[4][2])}")
    if c[4][0] != n[4][0] or c[4][1] != n[4][1]:
        print(f"       >>> LAPS STATE DIVERGES at end of call {i}")

# Count lap advancement per eval call
print("\n=== Lap advancement per eval call ===")
for i in range(min(10, len(clean_starts), len(clean_ends))):
    c_start = clean_starts[i]
    c_end = clean_ends[i]
    lap_adv = c_end[4][0] - c_start[4][0]
    print(f"  CLEAN [{i}]: lap {c_start[4][0]} -> {c_end[4][0]} (adv={lap_adv})")

for i in range(min(10, len(nodiv_starts), len(nodiv_ends))):
    n_start = nodiv_starts[i]
    n_end = nodiv_ends[i]
    lap_adv = n_end[4][0] - n_start[4][0]
    print(f"  NODIV [{i}]: lap {n_start[4][0]} -> {n_end[4][0]} (adv={lap_adv})")

# Show move_pair events during first eval call
print("\n=== move_pair events during first eval call ===")
clean_moves = [e for e in events_clean if e[0] == "move_pair"][:20]
nodiv_moves = [e for e in events_nodiv if e[0] == "move_pair"][:20]
print(f"CLEAN moves (first 20): {len(clean_moves)}")
for e in clean_moves[:10]:
    print(f"  at={e[1]} lap={e[4][0]} off={e[4][1]} pointer={e[4][2]}")
print(f"NODIV moves (first 20): {len(nodiv_moves)}")
for e in nodiv_moves[:10]:
    print(f"  at={e[1]} lap={e[4][0]} off={e[4][1]} pointer={e[4][2]}")
