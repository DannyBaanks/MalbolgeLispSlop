# MBIR v1 Architecture on `fixed-3^19` (`bolge19` / `fast20`)

**Status:** `[DESIGN_LOCKED]` (2026-12-03)  
**Target:** Bridge `MalbolgeLispSlop` (`fixed-3^19` native synthesis) and `MALBOLGE-MB-DATABASE` (`MBIR_VERSION = 0`) to execute real MalbolgeLISP v1.2 (Iczelia) natively inside Malbolge.

---

## 1. Why the architectural pivot

Through H110 (`slopsynth/native_lisp_v19.py`), native Mini-Lisp VMs use **unrolled combinational loops** over fixed 4-trit (`0..80`) registers:
- 41 single-character operators, fixed depth 3, 2 variables, 2 cons slots, 2 data-stack slots, 1 closure.
- Image size is already **373M cells** (near the `3^18 = 387M` ceiling).
- Every added operator grows the Malbolge image linearly; fixed registers cannot represent dynamic heap pointers, multi-char symbols, arbitrary-depth S-expressions, or real recursion.

To reach real MalbolgeLISP v1.2 (243 documented items in `spec/lisp-inventory-v1.json`: 80 builtins, 13 types, 19 semantics, 13 syntax rules, 7 REPL commands, 7 overloads, 104 error codes), we pivot from **unrolled Lisp circuits** to **one fixed fetch–decode–execute bytecode VM (`MBIR v1`) in `bolge19`**, with the Lisp reader, heap/GC, `eval`/`apply`, builtins, and REPL compiled into `MBIR v1` bytecode stored in guest RAM.

---

## 2. `MBIR v1` Contract (strict superset of frozen `MBIR_VERSION = 0`)

`MBIR_VERSION = 0` in `MALBOLGE-MB-DATABASE/mbir/mbir.py` remains frozen. `MBIR_VERSION = 1` adds only what is required to host a real Lisp runtime:

| Surface | `MBIR v0` | `MBIR v1` | Rationale |
|---|---|---|---|
| Opcodes | 18 (`0x00..0x11`: `HALT`, `PUSH_CONST`, `POP`, `DUP`, `LOAD_LOCAL`, `STORE_LOCAL`, `ADD`, `SUB`, `MUL`, `CMP_EQ`, `CMP_LT`, `CMP_GT`, `JUMP`, `JUMP_IF_FALSE`, `CALL`, `RETURN`, `OUT_BYTE`, `IN_BYTE`) | **20** (+`LOAD_MEM` `0x12`, `STORE_MEM` `0x13`) | Indirect pointer memory is mandatory for `cons`, lists, symbols, lexical environments, and GC |
| Word width | `u8` (mod 256) | **Wide ternary word** (start with 4-trit / 8-trit / 12-trit scalable to 18-trit in `bolge19`) | Packs `(tag, payload)` in one RAM cell (3 trits = 27 tags > 13 Lisp types; remaining trits = heap pointer / int payload) |
| Memory model | `locals[u8]` only | `CODE_RAM` (bytecode) + `DATA_RAM` (value stack + call frames + heap) | Single `O(1)` indirect memory primitive serves fetch, stack, locals, and heap |

---

## 3. Core Malbolge Engineering Primitive (H111 Gate)

In `slopsynth/native_asm.py`, `Laps` tracks a statically known data pointer `D` at every residue mod 94.

To achieve **`O(1)` indirect RAM access** in `fixed-3^19` Malbolge:
1. Malbolge's native `movd` (`40`, `'j'`) executes `D = mem[D]`.
2. Reading/writing a data cell via `crz`/`rot`/`movd` **does not encrypt** that RAM cell (only cells executed by `C` are encrypted).
3. **Key invariant — `D` re-anchoring**: after `movd` loads a dynamic address `addr` into `D` and performs the read/write at `mem[addr]`, the next `movd` must deterministically restore `D` to a **statically known anchor address** so `Laps` remains synchronized mod 94.
4. **Stride layout**: each RAM slot `i` occupies a tiny fixed stride (e.g., 2 cells: `[data_cell, return_anchor_ptr]` or `[return_anchor_ptr, data_cell]`) so that after operating on `mem[slot_i]`, `D` increments by `+1` onto `return_anchor_ptr`, and a single `movd` unconditionally restores `D` to the known anchor!

Let's verify that trick:
- Suppose RAM slot `i` lives at base address `RAM_BASE + i * STRIDE`:
  - Cell `RAM_BASE + i * STRIDE + 0`: **`val[i]`** (mutable data word).
  - Cell `RAM_BASE + i * STRIDE + 1`: **`ANCHOR_PTR`** (constant, initialized once to a known fixed address `D_ANCHOR`!).
- Sequence to read or write `val[i]` dynamically:
  1. Compute `PTR = RAM_BASE + i * STRIDE` in a known register cell `ptr_cell`.
  2. Position `D = ptr_cell`, execute `movd` → now **`D = RAM_BASE + i * STRIDE`** (pointing directly at `val[i]`)!
  3. Execute `crz` (or `rot`) on `val[i]` (with `C` advancing by 1, `D` advances to `RAM_BASE + i * STRIDE + 1`, which holds **`ANCHOR_PTR`**!).
  4. Immediately execute `movd` at `C+1` → **`D = mem[RAM_BASE + i * STRIDE + 1] = D_ANCHOR`**!
- **Result**:
  - **O(1) code size** regardless of whether RAM has 81, 729, or 100,000 slots!
  - **Zero loss of `D` synchronization** — after step 4, `D` is statically known (`D_ANCHOR`) again!
  - Works identically on both `bolge19` and upstream `fast20.c`!

---

## 4. Falsifiable Milestone Roadmap (H111–H120)

| Milestone | Deliverable | Verification Gate (Dual-VM `bolge19` + `fast20`) |
|---|---|---|
| **H111** | `slopsynth/native_mbir_ram.py` — `O(1)` indirect RAM (`mem_read`/`mem_write` via `movd` + stride anchor) | Dynamic read/write across ≥81 RAM cells with constant code size, `violations == 0`, dual-VM byte-exact parity |
| **H112** | `slopsynth/mbir_v1.py` (spec + reference) + minimal `MBIR v1` fetch–decode–execute VM (`HALT`, `PUSH_CONST`, `POP`, `DUP`, `IN_BYTE`, `OUT_BYTE`) | Bytecode programs in `CODE_RAM` match `mbir_v1_ref` on echo/cat/constants |
| **H113** | ALU + control flow in `MBIR v1` VM (`ADD`, `SUB`, `MUL`, `CMP_EQ/LT/GT`, `JUMP`, `JUMP_IF_FALSE`) | Arbitrary bytecode loops & arithmetic match `mbir_v1_ref` |
| **H114** | Call frames & locals in `MBIR v1` VM (`CALL`, `RETURN`, `LOAD_LOCAL`, `STORE_LOCAL`) | Recursive `fib(6)` runs natively from bytecode inside `bolge19` + `fast20` |
| **H115** | Indirect heap memory (`LOAD_MEM`, `STORE_MEM`) + full differential suite | 22/22 MBIR v0 corpus + dynamic linked-list / heap tests pass dual-VM |
| **H116** | `guest_ir/lisp/` → `MBIR v1` compiler (Phase 1): tagged values + bump allocator + `cons`/`car`/`cdr` | Arbitrary-length nested lists built and traversed in guest heap |
| **H117** | General S-expression reader + printer in `MBIR v1` bytecode | Arbitrary-depth parsing and multi-char symbols inside `bolge19` |
| **H118** | McCarthy `eval`/`apply` + lexical environments + `lambda`/closures + `define`/`if`/`quote` | Real recursive Lisp (`(define fact ...)`) evaluated natively |
| **H119** | MalbolgeLISP v1.2 builtins (numeric, list, combinator, higher-order) in `MBIR v1` bytecode | Automated coverage tracked against the 243 items in `spec/lisp-inventory-v1.json` |
| **H120** | Full MalbolgeLISP REPL (`.F`, `.A`, `.M`, `.R`, `.S`, error table) | Automated parity matrix report against Iczelia's MalbolgeLISP v1.2 |
