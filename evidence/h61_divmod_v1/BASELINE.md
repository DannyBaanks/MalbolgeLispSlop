# H61 — Baseline reproducible y estado del árbol

**Fecha:** 2026-12-01
**Rama:** `arena/e8904b0a-malbolgelispslop`
**Commit base:** `d99641fdbec8fd6132e0f98fd2251399919ff666` (H60)
**Árbol de trabajo:** limpio al iniciar (cero modificaciones previas).

## G01 — SHA registrados

| Artefacto | SHA-256 |
|---|---|
| `README.md` | `cf5cab6f1bc1dbd18af5f83d60810f23f08d5f6e6309305f1d9f5a0fb03f71d4` |
| `src/bolge19.zig` | `47758a3f667f4089f6029d86130b94f14f082d4c113a212b8ff571d84113e8a3` |
| `slopsynth/native_lisp_v8.py` | `10c07aad12032ca757c656b24075789acb0c156761acbd484fb23c9d48a66f03` |
| `.github/workflows/ci.yml` | `7d92d375e8f877eceefbffc615894f679f1ee12c92ccc167f90ddc181fbea3c6` |
| `evidence/h9_fast20_crosscheck_v1/upstream/fast20.c` | `607467b591f3446e7e54dfccfee0fff867a03f325ca2767ff49be71e8a431143` |

## Entorno de reproducción

- Python 3.11.2 (host); venv aislado en `build/venv`.
- `build/venv`: `z3-solver==4.16.0.0`, `pytest>=8.0`, `ziglang==0.16.0` (misma receta que CI).
- Zig 0.16.0 (vía `python -m ziglang`, shim `build/bin/zig`).
- VM `bolge19` construido: `build/bolge19` (Zig ReleaseFast).
- VM `fast20` construido desde el source pinned: `build/fast20` (`cc -O2`).
  Anteriormente estaba ausente; su ausencia causaba los skips (ver abajo).

## G02 — Resultados de las suites

### Suite unittest (definitiva, con `fast20` presente)

```
build/venv/bin/python -B -m unittest discover -s tests -t .
Ran 423 tests in 311.376s
OK
```

**423 tests, 0 fallos, 0 errores, 0 omitidos.**

### Suite diferencial pytest H34–H36

La CI ejecuta además `pytest tests/test_native_h[3456]*.py` (conformancia
diferencial de los REPL nativos multidígito / multiplicación / variables).
Es la suite pesada (imagenes de 8–25 MB; Malbolge ejecuta miles de millones de
pasos). Se lanzó con ambas VMs presentes; el resultado se registra en
`RUNS.md` al terminar. *(Estado pendiendo de la corrida en curso.)*

## Clasificación de los tests omitidos (skips)

En la primera corrida (sin `build/fast20`) se reportaron **10 skips**. Todos
eran decoradores `@unittest.skipUnless(ENGINE.is_file() and FAST20.is_file(),
...)` o `ENGINE.is_file()`: los tests que requieren el VM `fast20` (o solo
`bolge19`) se omiten cuando la VM correspondiente no está construida. Con
`fast20` construido, **ningún test quedó omitido**: los 10 casos ahora corren y
pasan. No hay skips por falta de dependencias (`z3`/`pytest`) ni por
diseño del test.

## Capacidades Lisp demostradas en H60 (v8)

H60 integra el **Mini-Lisp VM v8**, que en el código es un re-export de
`slopsynth/native_lisp_v7.py` (`native_lisp_v8.py` solo hace
`from .native_lisp_v7 import ... as ...`). La capacidad integrada y su
mecanismo real de ejecución dentro del guest son:

| Operación Lisp | Mecanismo real en el guest |
|---|---|
| `(+ a b)` | suma ternaria con acarreo por compuertas CRAZY (búcle `add_in_loop`), 4 trits (módulo 81), operandos dígito ASCII |
| `(- a b)` | resta ternaria con acarreo (complemento + suma),同上 |
| `(* a b)` | producto de dígitos por sumas repetidas (3 pasadas), módulo 81 |
| `(= a b)` | comparación por diferencia + prueba de ceros tritwise |
| `(< a b)` / `(> a b)` | comparación por broadcast de trits + OR |
| `(? c v)` | mux tritwise (cond no-cero → v, sino → '0') |
| `(s var v)` | escritura lap-safe de variable por `crazy` + mux |
| `x`, `p`, `!` | resolución de átomos a celdas de variables / ANS |
| `(P v _)`/`(K _ _)`/`(T _ _)` | pila de datos explícita (2 entradas) por mux |
| `(D op k)` / `(C a b)` | define 1-operador + llamada por re-evaluación |
| `(c a b)`/`(a p _)`/`(d p _)` | heap cons con 2 ranuras por mux + contador hp |
| `(A a b)`/`(O a b)`/`(N a _)` | lógica booleana tritwise |

**Dominio:** valores como dígitos ASCII en campos de 4 trits (mod 81);
S-expressions streaming de profundidad ≤ 3; una lectura de byte por vuelta.

**Ausente en H60 (y demostrada solo en REPLs separados de H26–H59):** `/`,
`%`, `^` (H59, frames de 9 bytes), `if` 3-árgulo (H33), dígitos múltiples
(H34/H47/H57), quote/eval (H58), bucles internos (H56). Esta ausencia motiva
la elección de H61 (ver `HYPOTHESIS.md`).
