# H62 Forensic Evidence Preservation

## 1. Repository State

- **Branch**: `arena/e8904b0a-malbolgelispslop`
- **Base commit**: `d99641fdbec8fd6132e0f98fd2251399919ff666` (main)
- **HEAD**: `d99641f` — H60: integrated fixed19 Mini-Lisp VM v8 differential conformance and CI glob

## 2. VM (Reference Malbolge Interpreter)

**Source**: `evidence/h9_fast20_crosscheck_v1/upstream/fast20.c`
**Build command**: `cc -O2 -w -o build/fast20 evidence/h9_fast20_crosscheck_v1/upstream/fast20.c`
**SHA256**: `ada26deabe5c577be55e06e2d32eee1565162ef461154ea695070e4467be388d`

## 3. Generator Hashes (SHA256)

| File | SHA256 |
|------|--------|
| `slopsynth/native_lisp_v7.py` | `9816085325fdc56aed789d0f89733f6fbf14f9ccfc8c01042b1f35480c0b7975` |
| `slopsynth/native_lisp_v9.py` | `23661f27bbe90cb21eb1cdf5c20df670c27122c90a7e05bbf93ea7df504783d2` |
| `slopsynth/native_lisp_v9_nodiv_clean.py` | `010a7112f4496ddc8f8890d9c8fa5c9a6717a91b9ef5c8f392c2e5e76738e4e0` |
| `slopsynth/native_lisp_v9_clean.py` | `efb26318f24c42dc061496e2c970341d7e72c42be22d3eac67b66a12c9033154` |
| `slopsynth/native_asm.py` | `528da3b0338e1f9ee059c15013af9a7c9e635a1e29e881bb39b5ce183cccef51` |
| `slopsynth/cycles.py` | `c422855ca317bebd46aa1bc9462fb44ddf304d5cc9a21d6c428ea32b6492b173` |

## 4. Image Hashes (SHA256)

| Variant | File | Size (bytes) | SHA256 |
|---------|------|-------------|--------|
| V7-CONTROL | `/tmp/v7_ref.mb` | 156,246,327 | `e9881775a132bc54640b9579ae77f4b19f064a78e093ca5aae20f7d3c19099d9` |
| V9-CONTROL | `/tmp/v9_test.mb` | 174,140,800 | `7c4228404e166485caa54d103c57dac0659e31689537da78c1e52cc7360d21d5` |
| V9-NODIV-CLEAN | `/tmp/v9_nodiv_clean.mb` | 161,026,791 | `017651f5af7eb592709a2cc8402157b7e7c73b23fc32472cb44a1919179ec055` |
| V9-CLEAN | `/tmp/v9_clean.mb` | 176,970,695 | `22ebcbc7f56c4ad7b4e18864edebfd4de000a5a0a5dea7f2b653ea4431fc5c6d` |

## 5. Control Results (VM `build/fast20`)

**Test input**: `(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)`

| Variant | Output | Status |
|---------|--------|--------|
| V7-CONTROL | `355530` | ✓ CORRECT |
| V9-CONTROL | (empty) | ✗ EMPTY |
| V9-NODIV-CLEAN | `355530` | ✓ CORRECT |
| V9-CLEAN | (empty) | ✗ EMPTY |

## 6. Reproduction Commands

```bash
# Build VM
mkdir -p build
cc -O2 -w -o build/fast20 evidence/h9_fast20_crosscheck_v1/upstream/fast20.c

# Build images
python3 -c "from slopsynth.native_lisp_v7 import build_lisp_v7; img=build_lisp_v7(rounds=3); open('/tmp/v7_ref.mb','wb').write(img.image)"
python3 -c "from slopsynth.native_lisp_v9 import build_lisp_v9; img=build_lisp_v9(rounds=3); open('/tmp/v9_test.mb','wb').write(img.image)"
python3 -c "from slopsynth.native_lisp_v9_nodiv_clean import build_lisp_v9; img=build_lisp_v9(rounds=3); open('/tmp/v9_nodiv_clean.mb','wb').write(img.image)"
python3 -c "from slopsynth.native_lisp_v9_clean import build_lisp_v9; img=build_lisp_v9(rounds=3); open('/tmp/v9_clean.mb','wb').write(img.image)"

# Run tests
echo -n "(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)" | ./build/fast20 /tmp/v7_ref.mb
echo -n "(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)" | ./build/fast20 /tmp/v9_test.mb
echo -n "(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)" | ./build/fast20 /tmp/v9_nodiv_clean.mb
echo -n "(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)" | ./build/fast20 /tmp/v9_clean.mb
```

## 7. Differential Trace (`/tmp/trace_divergence.py`)

Instruments `Memory.claim` to record all claims `(addr, value, kind)` during build.

**Method**: Patch `Memory.claim` with a tracer that logs `(addr, value, kind)` before calling the original. Run V9-CLEAN and V9-NODIV-CLEAN builds. Compare claim sequences.

**Result**:
- V9-CLEAN claims: **1,393,659**
- V9-NODIV-CLEAN claims: **1,273,811**
- First 643,682 claims are **identical**.
- **First divergence at index 643682**:
  - V9-CLEAN: `(291, 80, 'pointer')`
  - V9-NODIV-CLEAN: `(291, 83, 'pointer')`

**Divergence pattern**: Cells 291, 385, 479, 573, 667, 761, 855, 949, 1043, 1137, 1231... (spaced 94 = LAP) all diverge 80 vs 83.

## 8. Forensic Analysis

### 8.1 Refutation of `fires_first` hypothesis

- `PAIR_CYCLE = (70, 74)` in `slopsynth/cycles.py`
- `pair_cell(op, pos, fires_first)` returns `live` (70 or 74) if `fires_first`, else `encrypt(live)`
- `encrypt(70) = 74`, `encrypt(74) = 70`
- **Values 80 and 83 are NOT `pair_cell` values** — they cannot be 70 or 74
- `encrypt(80) = 66`, `encrypt(83) = 94` — 80 and 83 are **not in the same cycle** of the translation
- **Conclusion**: The `fires_first` hypothesis is **REFUTED**. The divergence is not about pair execution order.

### 8.2 Causal root: `free_regs` set divergence

- Values 80/83 are `pointer = cell - 22` values from `move` pairs
- V9-CLEAN: `move(80)` → accesses cell **102** (`reg_102`)
- V9-NODIV-CLEAN: `move(83)` → accesses cell **105** (`reg_105`)
- The divmod changes the **set** of `free_regs`:
  - V9-CLEAN: `{99,100,101,104,106,118,119,120}` (8 registers)
  - V9-NODIV-CLEAN: `{99,100,101,104,106,107,118,119,120,121}` (10 registers)
- Presumed leaked registers: **{107, 121}**
- Different `free_regs` → different `alloc()` pops → different register assignments → different cells accessed → different `move` pointers → divergent memory layout

### 8.3 Experiment matrix

| Variant | Description | Result |
|---------|-------------|--------|
| V9-NODIV | v9 sin divmod, sin clean | garbled ✗ |
| V7-PLUS-DIV | v7 + divmod | garbled ✗ |
| V7-PLUS-OPR | get_op al inicio | ✓ |
| V7-PLUS-MODANY | eq_const_sum | ✓ |
| V7-PLUS-BINOP | binop changes | ✓ |
| V7-PLUS-TAIL | hardcode b_start | ✓ |
| V7-PLUS-SLOT | bloqueo slot v9 | ✓ |
| V7-PLUS-ALL | todos cambios | ✓ |
| V7-PLUS-REORDER | orden free_regs | ✓ |
| V7-PLUS-CLAIM | claim_const | ✓ |
| V7-PLUS-END | end loop | ✓ |
| V7-PLUS-FULL | hardcode + end | PP ✗ |
| V7-PLUS-TAILEND | tail + end | PP ✗ |
| V7-PLUS-TAILSLOT | slot sin end | IndexError ✗ |
| V9-NODIV-CLEAN | sin divmod, make_tail limpio | ✓ `355530` |
| V9-CLEAN | divmod al inicio, make_tail limpio | vacío ✗ |
| V9-DIVLATE | divmod después de mul/acc | garbled ✗ |
| V9-COMBINED | fold k_div/k_mod en acc | garbled ✗ |
| V9-ORDER | salvar/restaurar orden free_regs | AssertionError ✗ |
| V9-SCRATCH | celdas 124/125 o 168/169 | Conflict ✗ |
| V9-LEAK | celda 51 + restore free_regs | Conflict ✗ |
| V9-SEPARAPS | Laps separado | AssertionError ✗ |
| V9-COND | divmod condicional | IndexError ✗ |

## 9. Refuted Hypotheses

| Hypothesis | Evidence | Verdict |
|------------|----------|---------|
| `fires_first` flag difference | 80/83 not pair_cell values; encrypt(80)=66≠83 | REFUTED |
| divmod is sole cause of V9-NODIV failure | V9-NODIV fails even without divmod | REFUTED |
| hardcode b_start alone causes garble | V7-PLUS-TAIL works | REFUTED |
| slot block alone causes garble | V7-PLUS-SLOT works | REFUTED |
| hardcode + slot block together cause V9-NODIV failure | V9-NODIV-CLEAN removes both → works | CONFIRMED (root cause of V9-NODIV) |
| Restoring free_regs order fixes divergence | V9-ORDER: set differs (8 vs 10), not just order | REFUTED |
| Combining k_div/k_mod into acc fixes | V9-COMBINED: garbled | REFUTED |
| divmod after mul/acc fixes | V9-DIVLATE: garbled | REFUTED |
| Separate Laps for divmod fixes | V9-SEPARAPS: AssertionError (off mismatch) | REFUTED |
| Scratch cells for divmod fix | V9-SCRATCH: Conflict (cells occupied) | REFUTED |
| Conditional divmod (only / and %) | V9-COND: IndexError (eq_const_sum allocates) | REFUTED (as implemented) |

## 10. Key Parameters

```
{"Y":82,"W":114,"U":115,"V":45,"C2":125,"M80":126,"table":60,"eof":51,
 "halt":59,"slack":3,"budget":5589,"P":68,"emit_tgt":70,"skip_tgt":76,
 "far":85*243}
```

- **BOOT_CELL=41**, **PAIR_GAP=4**, **STEP=81**, **FAR=26*81**, **LAP=94**
- **RESIDUE**: `{'input':43,'output':25,'rotate':59,'move':60,'crazy':82}`
- **reserved**: `{52,53,54,55,56,57,58,59,64,68,70,71,72,75,76,77,81}`
- **claim_const zone**: `(43,44,*range(46,51),*range(52,59),*range(61,82),*range(83,97),*range(97,124),*range(127,150))`
- **Occupied post-bootstrap**: 124=zero_p, 125=C2, 126=M80, 51=eof, 60=table
- **STRATEGY v9 FINAL**: `/` = `eq_const(ch_reg, k47)`; `%` = único `eq_const_sum(r, k38, k6)`

## 11. H62-B4 — Raíz definitiva de la divergencia (celda 81 = far-pointer slot)

**Instrumentación**: `Memory.claim` (`slopsynth/native_asm.py`) reportando `address==81`.
`native_asm.py` fue instrumentado temporalmente y revertido a limpio después.

**Resultado** (build `rounds=3`, stderr):

| Build | Primer `CLAIM81` | kind |
|-------|------------------|------|
| V9-CLEAN | `value=110` | `seed` |
| V9-NODIV-CLEAN | `value=100` | `seed` |

**Origen**: `Once.goto()` (`native_asm.py:93-103`). Cuando `address-1 >= 128` (dirección far),
calcula `pointer = 27 * ((address - 1) // 27)` y claimea `slot` (la celda 81) con
`seed(pointer)[0]`. Como `seed(v)[0] = v` para `v < 128`, **la celda 81 = `pointer`**.
Por tanto: **CLEAN `pointer=110`, NODIV `pointer=100`**.

**Conclusión**: el divmod, al ensamblarse, **avanzó `c`/`lap`**, reubicando las
direcciones far del código posterior del loop. `goto()` recalcula un `pointer`
distinto (110 vs 100) para alcanzar esa dirección, y ese pointer se almacena en
la celda 81 (`seed`). El valor distinto en la celda 81 es **la divergencia de
build** (NODIV=100 vs CLEAN=110) que H62-B3 observó en ejecución. No es una
escritura en ejecución: VM instrumentada (`build/fast20_mem81`,
`evidence/h62_fast20_trace_mem81.c`) confirmó **0 escrituras en la celda 81**
durante la ejecución (solo `INS_39`/`INS_62` con `d==mem+81`).

**Veredicto**: **INSERTAR el divmod en un punto intermedio del loop reubica
inherentemente el código posterior (direcciones far → pointer distinto → seed
distinto → cifrado distinto).** No se puede aislar en lap/base distinto (memoria
circular, loop principal alcanza todos los laps → colisión). La solución viable
es que **todo el loop esté reubicado coherente después del divmod** (divmod como
prelude absoluto, sin código del loop antes de él, jumps ajustados a las nuevas
direcciones).
