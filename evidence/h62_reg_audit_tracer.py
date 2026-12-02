"""H62-B Register Ownership & Lifetime Audit Tracer (v2).

Uses sys.setprofile to track call stack and instruments alloc/drop
via source-level injection. Determines whether registers 107/121 are
true leaks or legitimately alive.
"""
import sys, types, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# We'll create a patched module by source manipulation.
src = open(os.path.join(ROOT, 'slopsynth/native_lisp_v9_clean.py')).read()

# Add module-level trace state
src = src.replace(
    'def build_lisp_v9(',
    '_TRACE_EVENTS = []\n_TRACE_STACK = []\n\ndef build_lisp_v9(',
    1
)

# Instrument alloc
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
        caller = _TRACE_STACK[-1] if _TRACE_STACK else "?"
        _TRACE_EVENTS.append(("alloc", r, _V9_LIVE[0], caller, tuple(free_regs)))
        return r'''
assert old_alloc in src
src = src.replace(old_alloc, new_alloc)

# Instrument drop
old_drop = '''    def drop(r: int) -> None:
        free_regs.append(r)
        _V9_LIVE[0] -= 1'''
new_drop = '''    def drop(r: int) -> None:
        caller = _TRACE_STACK[-1] if _TRACE_STACK else "?"
        _TRACE_EVENTS.append(("drop", r, _V9_LIVE[0] - 1, caller, tuple(free_regs)))
        free_regs.append(r)
        _V9_LIVE[0] -= 1'''
assert old_drop in src
src = src.replace(old_drop, new_drop)

# Fix relative imports to absolute
src = src.replace('from ._native_eval_add import', 'from slopsynth._native_eval_add import')
src = src.replace('from .cycles import', 'from slopsynth.cycles import')
src = src.replace('from .native_asm import', 'from slopsynth.native_asm import')
src = src.replace('from .native_ir_loop import', 'from slopsynth.native_ir_loop import')

# Create module
mod = types.ModuleType('traced_v9_clean')
mod.__file__ = os.path.join(ROOT, 'slopsynth/native_lisp_v9_clean.py')
mod.__dict__['__name__'] = 'traced_v9_clean'
mod.__dict__['__package__'] = None
mod.__dict__['__module__'] = 'traced_v9_clean'
sys.modules['traced_v9_clean'] = mod
exec(compile(src, 'traced_v9_clean.py', 'exec'), mod.__dict__)

# Use sys.setprofile to track function call stack
TRACKED = {
    'keep', 'divmod_digits', 'copy', 'un', 'unary_ip', 'cz_consume',
    'oradd', 'mask_low4', 'add_in_loop', 'eq_const', 'eq_const_sum',
    'eval_binop_regs', 's_full', 'g_full', 's_01', 'g_01', 'broadcast_t3_is2',
    'is_zero4', 'mul_0_to_9', 'broadcast_t0', 'fold_eq_any', 'uniform',
    'load', 'reset', 'ctrl', 'shl', 'mux_update', 'mux_select',
}

profile_stack = []

def profiler(frame, event, arg):
    if event == 'call':
        func_name = frame.f_code.co_name
        if func_name in TRACKED:
            profile_stack.append(func_name)
            mod._TRACE_STACK[:] = profile_stack
    elif event == 'return':
        if profile_stack:
            profile_stack.pop()
            mod._TRACE_STACK[:] = profile_stack
    return profiler

sys.setprofile(profiler)

try:
    img = mod.build_lisp_v9(rounds=3)
    print(f"Build OK: {len(img.image)} cells")
except Exception as e:
    print(f"Build error: {type(e).__name__}: {e}")

sys.setprofile(None)

events = mod._TRACE_EVENTS
print(f"Total events: {len(events)}")

# Analyze
from collections import defaultdict
allocated = defaultdict(int)
dropped = defaultdict(int)
for ev in events:
    if ev[0] == 'alloc':
        allocated[ev[1]] += 1
    elif ev[0] == 'drop':
        dropped[ev[1]] += 1

print("\n=== REGISTER LIFECYCLE SUMMARY ===")
print(f"{'Reg':>6} {'Alloc':>6} {'Drop':>6} {'Net':>6}  Status")
leaked = []
for r in sorted(allocated.keys()):
    a = allocated[r]
    d = dropped.get(r, 0)
    net = a - d
    if net > 0:
        status = f"LEAKED ({net} undropped)"
        leaked.append(r)
    elif net < 0:
        status = f"OVER-DROPPED ({-net})"
    else:
        status = "balanced"
    print(f"{r:>6} {a:>6} {d:>6} {net:>6}  {status}")

print(f"\n_V9_LIVE final: {mod._V9_LIVE[0]}")
print(f"_V9_PEAK: {mod._V9_PEAK[0]}")
print(f"Leaked registers: {leaked}")

# Detailed trace for 107 and 121
for target_r in [107, 121]:
    reg_evs = [ev for ev in events if ev[1] == target_r]
    print(f"\n=== DETAILED TRACE FOR REG {target_r} ({len(reg_evs)} events) ===")
    for ev in reg_evs[:50]:
        print(f"  {ev[0]:>6} reg={ev[1]} live={ev[2]} caller={ev[3]:>20} free={list(ev[4])}")
    if len(reg_evs) > 50:
        print(f"  ... ({len(reg_evs) - 50} more events)")
