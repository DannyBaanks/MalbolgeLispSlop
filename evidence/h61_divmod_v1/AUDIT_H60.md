# H61 — Auditoría diferencial independiente de H60 (Track B)

**Fecha:** 2026-12-01
**Alcance:** determinar si los tests existentes podrían aprobar con una
semántica incorrecta, y construir oráculos/controles que lo detecten.

## B01 — Independencia del oráculo

Se inspeccionaron los tres motores de ejecución y el oráculo de referencia:

| Implementación | Idioma | CRAZY | ROTATE | Encriptación | Memoria > imagen |
|---|---|---|---|---|---|
| `src/bolge19.zig` | Zig | tabla `CRAZY_TBL` + `CRZ2` | `mrot` | `XLAT_CONCAT` (135) | chain + patrón período 6 (`PAGE=65536`) |
| `evidence/.../fast20.c` | C (upstream) | `crz`/`crz2` | `mrot` | misma cadena `XLAT_CONCAT` | chain + patrón período 6 (`sysconf`) |
| `slopsynth/model.py` | Python | `_CRAZY_TABLE` | `_rotate` | `_TRANSLATION` | chain + patrón período 6 |
| `native_lisp_v7.reference` | Python | no usa CRAZY directamente | no usa rotate directamente | — | — |

**Dependencias compartidas (hallazgos):**

1. **Comparten el *spec* (constantes), no el código.** Las tres VM comparten
   la tabla CRAZY, la tabla base-9 `crz2`, la cadena de encriptación
   `XLAT_CONCAT`, `END = 3^19`, los offsets de dispatch `offs[]` y la identidad
   de EOF. Son implementaciones independientes (Zig/C/Python) del mismo spec
   fixed19. Por tanto, un error *de especificación* (una constante mal copiada
   del spec) sería compartido por las tres y **no lo detectaria** el
   diferencial entre VMs. Este es el hueco que cubre B02.
2. **El oráculo de semántica Lisp comparte el *diseño del lenguaje* con el
   compiador.** `native_lisp_v7.reference()` interpreta el lenguaje directamente
   (máquina de pila Python); el guest lo compila a circuitos CRAZY. Son niveles
   distintos, pero ambos written por el mismo autor a partir del mismo diseño.
   Un error de *diseña* semántico (por ejemplo, una convención de codificación
   equivocada) podría copiarse en ambos y pasar el diferencial. B02/B03
   abordan esto con un oráculo de semántica pura y propiedades metamórficas.
3. **El generador Python fija los layouts** (`PARAMS` congelados, seeds de
   byte, tablas de despacho). Los tests usan las imágenes generadas por ese
   mismo generador. Un error en la *colocación* (no en la semántica) sería
   compartido por test e imagen. Los controles negativos de imagen (mutantes)
   son el antídoto existente y se reutilizan en H61.

**Conclusión (B01):** el diferencial H60 (`bolge19` vs `fast20` vs `reference`)
detecta *divergencias de implementación*, pero no errores de spec ni errores
de diseño semántico compartidos. Se construye un oráculo independiente.

## B02 — Oráculo mínimo independiente

**`tools/h61_ternary_oracle.py`**: referencia autocontenida, derivada del spec
de Malbolge/fixed19, que **no importa** `slopsynth` ni ninguna VM. Exponer:
tabla CRAZY completa 3×3, `crazy`, `rotate`, `END`, `EOF_VALUE`, y checks de
propiedades. Se verifica contra:

- **Directamente contra ambas VMs** (`tests/test_h61_oracle.py`): un probe
  de una sola pasada computa `crazy(rotate(s), d0)` e imprime el byte bajo;
  se compara con el oráculo para una matriz de semillas y divisores
  (incluyendo 0, 1, 2 y bordes). **PASS** en `bolge19` y `fast20`.
- **Contra el modelo Python** (`model._crazy`/`_rotate`) de forma exhaustiva
  sobre todos los bytes (256×256 para CRAZY, 256 para ROTATE). **PASS**.

### Hallazgo de auditoría: la semántica real de ROTATE

El oráculo inicial asumía rotación de los **19 trits** (periodo 19). La
verificación directa contra las VMs **refutó** esa suposición:

> En la variante fixed19, `rotate` rota los **19 trits inferiores** (trits 0..17)
> un paso a la derecha y **fija el trit 18**. Por tanto `rotate` tiene periodo
> **18**, no 19, y el trit superior es invariante.

Fórmula (coincidente en `bolge19.zig`, `fast20.c` y `model.py`): con
`b = x % 3^18`, `m = b % 3`, `q = b // 3`:
`rotate(x) = q + m * 3^17 + (x - b)`.

El oráculo se corrigió para coincidir con el spec real de la variante. Esto es
exactamente el tipo de suposición que un oráculo independiente debe cuestionar:
un test que asumiera rotación de 19 trits pasaría en un modelo erróneo y
fallaria (o viceversa) frente a la VM real.

## B03 — Pruebas metamórficas

Verificadas en `oracle.metamorphic()` (no asumidas):

- `rotate^18 == identidad` (periodo 18, no 19). **DEMONSTRATED** (ejecutado).
- `rotate` fija el trit 18 (invariante). **DEMONSTRATED**.
- `rotate` es una biyección del dominio. **DEMONSTRATED**.
- CRAZY cerrada en el dominio (trit a trit dentro de `0..3^19-1`). **DEMONSTRATED**.
- CRAZY sobre un solo trit reproduce la tabla 3×3. **DEMONSTRATED**.
- EOF = `END-1` (19 trits a 2), byte bajo `0xDA`. **DEMONSTRATED**.

**No se atribuyen a CRAZY propiedades algebraicas** (no es conmutativa, ni
asociativa, ni tiene identidad); solo se verifican propiedades derivables de
la tabla tritwise.

## B04 — Controles negativos

En `tests/test_h61_oracle.py` (`OracleNegativeControls`), mutaciones temporales
y aisladas (no se conservan en el código final):

1. **Tabla CRAZY mutada** (`TBL[1][2]: 2 -> 0`): `crazy_table_check()` falla.
   **Detectada.**
2. **Tabla mutada que cambia `crazy`** (`TBL[2][2]: 1 -> 0`): el valor de
   `crazy(2,2,trits=1)` difiere del spec. **Detectada.**
3. **Expectativa incorrecta**: un byte esperado alterado difiere del oráculo.
   **Detectada.**
4. **Semilla de probe corrupta** (`d0: 30 -> 31`): la salida del VM cambia.
   **Detectada** (la comprobación es sensible a la entrada real, no a una
   constante).

**Conclusión (B04):** los controles negativos detectan mutaciones de tabla, de
resultado esperado y de entrada. **DEMONSTRATED**.

## Gates cubiertos por este documento

- **G03** — Arquitectura ternaria y variante caracterizadas (Track A + B02).
- **G04** — Oráculo independiente para operaciones fundamentales: **DEMONSTRATED**.
- **G05** — Controles negativos detectados: **DEMONSTRATED**.
