# H64 Checkpoint de Continuidad (I04)

## Estado
- **HEAD**: d99641fdbec8fd6132e0f98fd2251399919ff666
- **Branch**: arena/e8904b0a-malbolgelispslop (active)
- **Variante activa**: native_lisp_v9_h64_strict_div.py (v9_clean + StrictAlloc, double-drop fijado, reorden D04)
- **Gate alcanzado**: A (oracle+baseline) DEMONSTRATED; B (allocator NODIV) SATISFIED;
  B (allocator DIVMOD) primary-fix DEMONSTRATED, register-budget BLOCKED; D BLOCKED (1-register excess)

## Archivos creados (H64)
- slopsynth/h64_strict_alloc.py — allocator estricto con modelo de propiedad (B02-B05).
- tests/test_h64_strict_alloc.py — 11 tests unitarios (C02), todos PASS.
- slopsynth/native_lisp_v9_h64_strict.py — NODIV + StrictAlloc. 0 violaciones, output 355530.
- slopsynth/native_lisp_v9_h64_strict_div.py — v9_clean + StrictAlloc + double-drop fix + reorder.
- slopsynth/native_lisp_v9_h64_measure.py — modo no-estricto para medir pico (evidencia).
- evidence/h64_evidence_ledger.md — ledger de hipótesis.

## Oráculo (Block A)
- Source: refs/malbolge-lisp/fast20.c, sha256 89d6e89101d36dce39c0b9abcbab344f9a530b08690db9231c4861d2df55552f
- Binary: build/fast20, sha256 28b15baa0d98046d7bc7bd559f98b60c4215c5b6a39aa35ce199a0861548a2bc
- Compiler: cc (Debian 12.2.0-14+deb12u1) 12.2.0, flags: -O2 -w
- Dialect: Malbolge Unshackled 3^19, u32 words, cipher xlat con guarda mem[c]<135, INS_81=halt.
- NOT intercambiable con mb_ref.c (BolgeForge, Classic 3^10): dominios distintos.

## Baseline reproducible (Block A03)
stdin = b"(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)"
| Variante | size | sha256[:16] | output |
|----------|------|-------------|--------|
| V7-CONTROL | 156246327 | e9881775a132bc54 | 355530 |
| V9-CONTROL | 174140800 | 7c4228404e166485 | (vacío) |
| V9-NODIV-CLEAN | 161026791 | 017651f5af7eb592 | 355530 |
| V9-CLEAN | 176970695 | 22ebcbc7f56c4ad7 | (vacío) |

## Comandos de reproducción
```
mkdir -p build && cc -O2 -w -o build/fast20 refs/malbolge-lisp/fast20.c
python3 tests/test_h64_strict_alloc.py                       # C02: 11/11 PASS
python3 -c "from slopsynth.native_lisp_v9_h64_strict import build_lisp_v9 as b; r=b(); print(r.cells['ALLOC'])"  # NODIV: 0 violaciones
python3 -c "from slopsynth.native_lisp_v9_h64_strict_div import build_lisp_v9 as b; b()"  # DIV: POOL_EXHAUSTED (bloqueo legítimo)
./build/fast20 build/h64_nodiv_strict.mb <<< '(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)'  # 355530
```

## Defectos abiertos
1. DIVMOD register-budget: peak 16 scratch > pool 15. Causa primaria (double-drop diff_c)
   FIXADA. Exceso de 1 registro en res_div add_in_loop (s_full). Estrategias evaluadas:
   reorden D03-B (insuficiente). Próximo legítimo: D03-G (suma de menor presión) o
   H1 (divmod de baja presión / cociente-resto incremental). NO por aliasing.

## Hipótesis descartadas (preservadas)
- "drop(diff_c) es load-bearing" — FALSIFIADA como reparación. Era load-bearing solo por
  aliasing (falsa celda libre). Su eliminación es la corrección legítima.
- Reorden res_div-before-get_op como solución completa — FALSIFIADA (pico en res_div mismo).
- Las 5 correcciones semánticas del divmod (b_inv/b_neg/b_zero/op_r/broadcast) — HIPÓTESIS
  por inspección, NO ejecutadas. Revisar en Block E (todavía no integradas en strict_div).

## Próxima acción concreta
Aplicar el allocator estricto como herramienta de verificación para Block E/H:
distinguir (a) corregir los 5 defectos semánticos del divmod con verificación de salida,
(b) reducir la presión de s_full/add_in_loop (D03-G) o rediseñar divmod de baja presión (H1),
con el objetivo de que el pico caiga a <=15 sin violaciones. NO añadir aliasing.
