"""H62-B3 Semantic Checkpoint Tracer.

Python Malbolge interpreter that captures logical state checkpoints and
compares V9-CLEAN vs V9-NODIV-CLEAN execution to find the first point where
the two programs diverge semantically (not just structurally).

Logical state = (c, a, d, mem[c], mem[d], output so far).
"""
import sys, json, mmap, os
WORKDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.mb_work')
os.makedirs(WORKDIR, exist_ok=True)

# Malbolge constants
END = 1162261467
CRAZY = [
    1,0,0,9,1,0,2,9,2,2,1,
    4,3,3,1,0,0,1,0,0,9,9,9,9,9,9,9,
    4,3,5,1,0,2,1,0,2,9,9,9,9,9,9,9,
    5,5,4,2,2,1,2,2,1,9,9,9,9,9,9,9,
    4,3,3,1,0,0,7,6,6,9,9,9,9,9,9,9,
    4,3,5,1,0,2,7,6,8,9,9,9,9,9,9,9,
    5,5,4,2,2,1,8,8,7,9,9,9,9,9,9,9,
    7,6,6,7,6,6,4,3,3,9,9,9,9,9,9,9,
    7,6,8,7,6,8,4,3,5,9,9,9,9,9,9,9,
    8,8,7,8,8,7,5,5,4,9,9,9,9,9,9,9,
]
# crz2 table (the first 9*9 table used for multiplication)
CRZ2 = CRAZY[:81]
# crz table (the 3*3 table used at the end)
CRZ = CRAZY[81:90]

INSTR_TABLE = (
    "SOMEBODY MAKE ME FEEL ALIVE"
    "[hj9>,5z]&gqtyfr$(we4{WP)H-Zn,[%\\3dL+Q;>U!pJS72FhOA1CB6v^=I_0/8|jsb9m<.TVac`uY*MK'X~xDl}REokN:#?G\"i@"
    "AND SHATTER ME"
)

A1_OFF = 94 - ((END - 1) // 6 - 29524) % 94
A2_OFF = 94 - ((END - 1) // 3 - 59048) % 94
OFFS = [0, (A1_OFF - (END // 3)) % 94 + 94, (A2_OFF - (2 * (END // 3))) % 94 + 94]


def mrot(x):
    t = END // 3
    b = x % t
    m = b % 3
    d = b // 3
    return d + m * (t // 3) + (x - b)


def mcrz(a, d):
    """Malbolge crazy operation (multiplication mod)."""
    r = 0
    k = 1
    for _ in range(19 // 2):
        am = a % 9
        ad = a // 9
        dm = d % 9
        dd = d // 9
        r += k * CRZ2[am + 16 * dm]
        a, d, k = ad, dd, k * 9
    # odd case: 19 % 2 == 1
    am = a % 3
    ad = a // 3
    dm = d % 3
    dd = d // 3
    r += k * CRZ[am + 4 * dm]
    return r % END


def trace_malbolge(image_path, max_steps=2_000_000, checkpoint_every=100000, output_ckpts=None):
    """Run a Malbolge program and return checkpoints of logical state."""
    with open(image_path, 'rb') as f:
        data = f.read()

    mem_size = ((len(data) + 3) // 4 * 4) + 6
    mem = [0] * mem_size
    for i, b in enumerate(data):
        mem[i] = b
    # Fill remaining with mcrz pattern
    for i in range(len(data), mem_size):
        mem[i] = mcrz(mem[i-1], mem[i-2]) if i >= 2 else 0

    # pat array
    pat = [0] * 6
    n2, n1 = mem[mem_size - 2], mem[mem_size - 1]
    for i in range(6):
        n0 = mcrz(n1, n2)
        pat[i] = n0
        n2, n1 = n1, n0

    # jump table
    j = [0] * 94
    # We'll use a dict for goto simulation
    c = 0
    a = 0
    d = 0  # d = mem + d_offset, but we track d_offset

    checkpoints = []
    output = bytearray()
    steps = 0

    # Simulate the C program's flow
    # j[4]=INS_4, j[5]=INS_5, j[23]=INS_23, j[39]=INS_39, j[40]=INS_40, j[62]=INS_62, j[68]=INS_68, j[81]=INS_81
    # BRA: goto j[(c + mem[c] + offs[c/(END/3)])%94]
    # We use a state machine with labels

    # The C code uses labels. Let's simulate with a loop and a 'pc' (program counter)
    # that maps to instruction labels.
    # Labels: 0=INS_DEF (NXT), 4=INS_4, 5=INS_5, 23=INS_23, 39=INS_39, 40=INS_40, 62=INS_62, 68=INS_68, 81=INS_81

    # Actually the C code: BRA at the top sets the initial jump. Then each label ends with NXT (except some).
    # NXT = mem[c] = INSTR_TABLE[mem[c]]; c++; d++; BRA
    # So NXT: self-encrypt, c++, d++, then jump again.
    # INS_4: c=*d; NXT
    # INS_5: putchar(a); NXT
    # INS_23: CR=getchar(); a=CR==EOF?END-1:CR; NXT
    # INS_39: a=*d=mrot(*d); NXT
    # INS_40: d=mem+*d; NXT
    # INS_62: a=*d=mcrz(a, *d); (no NXT, falls through to INS_68)
    # INS_68: NXT
    # INS_81: return 0

    # Let's simulate this with a label-based approach
    # pc = current label (0=DEF, 4=4, 5=5, 23=23, 39=39, 40=40, 62=62, 68=68, 81=81)
    # We need to handle the initial BRA and the NXT macro

    # d is a pointer. In C, d=mem (as a pointer). d++ advances the pointer.
    # In Python, we track d as an integer offset from mem base.
    # d = mem + d_offset, so mem[d_offset] = *d

    def encrypt_and_advance(c, d_off):
        # NXT: mem[c] = INSTR_TABLE[mem[c]]; c++; d++; BRA
        val = mem[c]
        mem[c] = ord(INSTR_TABLE[val])
        c += 1
        d_off += 1
        # BRA: goto j[(c + mem[c] + offs[c/(END/3)])%94]
        region = c // (END // 3)
        if region < 3:
            off = OFFS[region]
        else:
            off = 0
        target = (c + mem[c] + off) % 94
        return c, d_off, target

    # Initial BRA
    region = c // (END // 3)
    if region < 3:
        off = OFFS[region]
    else:
        off = 0
    pc = (c + mem[c] + off) % 94

    # Jump table
    labels = {4: 'ins4', 5: 'ins5', 23: 'ins23', 39: 'ins39', 40: 'ins40', 62: 'ins62', 68: 'ins68', 81: 'ins81'}

    stdin_data = b"(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)"
    stdin_pos = 0

    while steps < max_steps:
        steps += 1

        # Capture checkpoint
        if steps % checkpoint_every == 0 or output_ckpts is not None and len(output) > output_ckpts[-1] + 1:
            if output_ckpts is not None:
                output_ckpts.append(len(output))
            ckpt = {
                'step': steps,
                'c': c,
                'a': a,
                'd': d,
                'mem_c': mem[c] if c < len(mem) else None,
                'mem_d': mem[d] if d < len(mem) else None,
                'output': bytes(output[-20:]).hex(),  # last 20 bytes hex
            }
            checkpoints.append(ckpt)

        # Execute current label
        if pc == 0:  # INS_DEF: NXT
            c, d, pc = encrypt_and_advance(c, d)
        elif pc == 4:  # INS_4: c = *d; NXT
            c = mem[d]
            c, d, pc = encrypt_and_advance(c, d)
        elif pc == 5:  # INS_5: putchar(a); NXT
            output.append(a & 0xFF)
            c, d, pc = encrypt_and_advance(c, d)
        elif pc == 23:  # INS_23: getchar
            if stdin_pos < len(stdin_data):
                a = stdin_data[stdin_pos]
                stdin_pos += 1
            else:
                a = END - 1
            c, d, pc = encrypt_and_advance(c, d)
        elif pc == 39:  # INS_39: a = *d = mrot(*d); NXT
            mem[d] = mrot(mem[d])
            a = mem[d]
            c, d, pc = encrypt_and_advance(c, d)
        elif pc == 40:  # INS_40: d = mem + *d; NXT
            d = mem[d]
            c, d, pc = encrypt_and_advance(c, d)
        elif pc == 62:  # INS_62: a = *d = mcrz(a, *d); fall through to 68
            mem[d] = mcrz(a, mem[d])
            a = mem[d]
            pc = 68  # fall through
        elif pc == 68:  # INS_68: NXT
            c, d, pc = encrypt_and_advance(c, d)
        elif pc == 81:  # INS_81: halt
            break
        else:
            # Unknown label, treat as NXT
            c, d, pc = encrypt_and_advance(c, d)

        if pc not in labels and pc != 0:
            # If target is not a label, it goes to INS_DEF (NXT)
            # In the C code, j[i]=&&INS_DEF for all non-label i
            if pc not in labels:
                pass  # already handled: target becomes pc, and if pc==0 it's DEF

        if pc == 81:
            break

    return checkpoints, bytes(output), steps


def compare_checkpoints(ckpt_a, ckpt_b, label_a, label_b):
    """Find first diverging checkpoint between two lists."""
    min_len = min(len(ckpt_a), len(ckpt_b))
    for i in range(min_len):
        a = ckpt_a[i]
        b = ckpt_b[i]
        if a['c'] != b['c'] or a['a'] != b['a'] or a['d'] != b['d']:
            print(f"\n>>> FIRST SEMANTIC DIVERGENCE at step {a['step']} (checkpoint #{i})")
            print(f"    {label_a}: c={a['c']} a={a['a']} d={a['d']} mem_c={a['mem_c']} mem_d={a['mem_d']}")
            print(f"    {label_b}: c={b['c']} a={b['a']} d={b['d']} mem_c={b['mem_c']} mem_d={b['mem_d']}")
            return i
        # Also check output divergence
        if a['output'] != b['output']:
            print(f"\n>>> OUTPUT DIVERGENCE at step {a['step']} (checkpoint #{i})")
            print(f"    {label_a}: output_tail={a['output']}")
            print(f"    {label_b}: output_tail={b['output']}")
            return i
    return min_len


if __name__ == '__main__':
    # Compare V9-CLEAN vs V9-NODIV-CLEAN
    ckpt_clean, out_clean, steps_clean = trace_malbolge(os.path.join(WORKDIR, 'v9_clean.mb'), max_steps=2_000_000, checkpoint_every=10000)
    print(f"V9-CLEAN: {steps_clean} steps, output len={len(out_clean)}")

    ckpt_nodiv, out_nodiv, steps_nodiv = trace_malbolge(os.path.join(WORKDIR, 'v9_nodiv_clean.mb'), max_steps=2_000_000, checkpoint_every=10000)
    print(f"V9-NODIV-CLEAN: {steps_nodiv} steps, output len={len(out_nodiv)}")

    result = compare_checkpoints(ckpt_clean, ckpt_nodiv, 'V9-CLEAN', 'V9-NODIV-CLEAN')
    if result == min(len(ckpt_clean), len(ckpt_nodiv)):
        print(f"\nNo divergence found in {result} checkpoints.")
        print(f"V9-CLEAN output: {out_clean[:30].hex()}")
        print(f"V9-NODIV-CLEAN output: {out_nodiv[:30].hex()}")
