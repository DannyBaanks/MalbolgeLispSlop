# H64 Evidence Ledger

States: OPEN | SUPPORTED | FALSIFIED | DEMONSTRATED | NOT_DEMONSTRATED | BLOCKED

| ID | Hypotheses | Experiment | Result | Evidence | State |
|----|-----------|------------|--------|----------|-------|
| H64-A01 | fast20.c patched is a clean oracle | compile + sha256 | binary sha 28b15baa...; source sha 89d6e891... | build/fast20, refs/malbolge-lisp/fast20.c | DEMONSTRATED |
| H64-A02 | Programs are REPLs requiring stdin | run 4 controls with/without stdin | without stdin: all empty; with stdin `(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)`: V7=355530, NODIV=355530, V9=empty, V9-CLEAN=empty | evidence/h64_baseline_manifest.txt | DEMONSTRATED |
| H64-A03 | Baseline reproducible | rebuild 4 controls, hash, run | V7 e9881775, V9 22ebcbc7, NODIV 017651f5, V9-CLEAN 22ebcbc7; outputs match H63 | evidence/h64_baseline_manifest.txt | DEMONSTRATED |
| H64-B02 | Strict allocator ownership model is verifiable | 11 unit tests (copy/consume/drop/reuse/stale/reserved/exhaust) | 11/11 pass | tests/test_h64_strict_alloc.py | DEMONSTRATED |
| H64-B-NODIV | NODIV-CLEAN has zero ownership violations under strict allocator | build native_lisp_v9_h64_strict (NODIV + StrictAlloc) | build OK, 0 violations, peak=43 (30 perm + 13 scratch), output 355530 | native_lisp_v9_h64_strict.py | DEMONSTRATED |
| H64-B-DIV-PRIMARY | Primary divmod violation is double-drop of diff_c | build native_lisp_v9_h64_strict_div (v9_clean + StrictAlloc) | FIRST violation: USE_AFTER_FREE addr=104 drop gen=269; callers eval_binop_regs:786 -> divmod_digits:750 | AllocViolation stack | DEMONSTRATED |
| H64-B-DIV-CAUSE | broadcast_t3_is2 consumes its argument; explicit drop(diff_c) is a double-drop | inspect broadcast_t3_is2 body + divmod loop line 748-750 | broadcast_t3_is2 has drop(r); caller also drop(diff_c) | native_lisp_v9_h64_strict_div.py:748-750 | DEMONSTRATED |

## Discarded / corrected prior conclusions (preserved, not rewritten)
- H63 "root cause = aliasing by double-drop" — now instrumentationally confirmed as the PRIMARY
  violation (H64-B-DIV-PRIMARY). The 2280/2014/2638 DUP-DROP counts were a CASCADE; the first
  is drop(diff_c) at divmod_digits:750.
- H63 "drop(diff_c) is load-bearing" — FALSE as a repair principle. It was load-bearing only
  because it created a fake free slot (aliasing). Removing it is the legitimate fix; the resulting
  pool pressure must be solved by liveness reduction, not aliasing.
- H63 five divmod semantic defects (b_inv/b_neg/b_zero/op_r/broadcast) — HYPOTHESES by inspection,
  NOT yet executed-verified. To be reviewed independently in Block E.

## H64-D — Liveness y presupuesto físico (divmod)

| ID | Hypothesis | Experiment | Result | Evidence | State |
|----|-----------|------------|--------|----------|-------|
| H64-D04a | After fixing primary double-drop, divmod build is pool-blocked (not corrupt) | build native_lisp_v9_h64_strict_div with StrictAlloc (strict) | POOL_EXHAUSTED at alloc (not a semantic violation); strict allocator correctly refuses to fabricate a 16th scratch | AllocViolation POOL_EXHAUSTED | DEMONSTRATED |
| H64-D04b | Peak scratch demand = 16, pool = 15 (excess exactly 1) | non-strict measure of strict_div | sa.peak=43 = 28 permanents + 15 scratch; 16th alloc fails | native_lisp_v9_h64_measure.py | DEMONSTRATED |
| H64-D04c | Peak site is res_div add_in_loop, with both divmod outputs alive | full stack at POOL_EXHAUSTED | eval_binop_regs:795 res_div=add_in_loop(q_digit,k48) -> s_full -> un -> alloc; q_digit+r_digit both live | traceback | DEMONSTRATED |
| H64-D04d | Reordering res_div before get_op (q_digit last-use) reduces peak | apply reorder, rebuild strict | peak unchanged (peak is at res_div itself, q_digit already freed there); still POOL_EXHAUSTED | strict_div rebuild | FALSIFIED (this reorder alone insufficient) |
| H64-D04e | Both divmod outputs must coexist until both res_* computed (2-value floor) | dependency analysis | q_digit needed for res_div, r_digit for res_mod; neither can die before its res_*; floor = 2 outputs + s_full internals | eval_binop_regs structure | SUPPORTED |

## BLOCK STATE
- Gate B (allocator, NODIV): SATISFIED — strict allocator, 0 violations, output 355530.
- Gate B (allocator, DIVMOD): primary violation (double-drop) FIXED; remaining is a
  legitimate REGISTER-BUDGET BLOCK (peak 16 > pool 15), NOT corruption. Classified BUILD_BLOCKED.
- Gate D: BLOCKED on the 1-register excess. Reduction strategies evaluated: reorder (D03-B)
  insufficient. Next legitimate options: D03-G (low-pressure divmod / lower-pressure addition)
  or H1 (incremental quotient/remainder). NOT solved by aliasing (forbidden).
