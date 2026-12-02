# H61 — Hipótesis y diseño (Track C)

## Hipótesis (formulada antes de implementar)

> **La operación `/` (división entera) y `%` (módulo) sobre operandos de un
> solo dígito pueden ejecutarse completamente dentro del guest Malbolge, mediante
> circuitos ternarios de resta repetida no desplegada (hasta 9 vueltas) que
> reutilizan los primitivos ya demostrados de comparar/restar/mux
> (`broadcast_t3_is2`, `add_in_loop`, `keep`/`mux_select`, `is_zero4`),
> preservando el comportamiento de referencia `a//b` y `a%b` (con `b = 0 -> '0'`)
> para el corpus declarado de operandos de un dígito.**

El resultado lo produce el programa Malbolge ejecutado en la VM; el host solo
genera la imagen y computa la referencia de semántica pura (división entera
Python, sin código compartido con el compilador).

## Condiciones que demostrarían que la hipótesis es incorrecta

1. Alguno de los casos del corpus produce en el guest un resultado distinto de
   la referencia independiente (`/` o `%`).
2. El circuito no puede colocarse sin `Conflict` (presión de registros/celdas).
3. La imagen no carga o no ejecuta en `bolge19` o en `fast20`.
4. `bolge19` y `fast20` difieren en algún caso.
5. La restricción de dominio (operandos de un dígito) no se puede imponer de
   forma limpia y el circuito da resultados erróneos fuera del dominio
   sin que el corpus lo detecte.

## Elección de la capacidad (por inspección del repo)

H60 (v8) integra: `+ - * = < > ? s x p ! P K T D C c a d A O N`. Las
capacidades demostradas solo en REPLs separados son `/ % ^` (H59, frames de
9 bytes), `if` (H33), dígitos múltiples (H34/H47/H57), quote/eval (H58),
bucles (H56). Se elige **`/` y `%` integradas en el evaluador streaming v8**,
porque la división es la operación aritmética que más exige la composición de
los primitivos ternarios (comparar + restar + mux en bucle) y expone con
claridad los límites del runtime ternario y del compilador, con un alcance
experimental razonable. `^` se deja para H62 (potencia = mul repetida, aún más
costosa).

## Semántica fijada (perfil fixed19, como la elección 2^26 del spec)

Valores: dígitos ASCII `'0'..'9'` (48..57). `a_digit = a - 48`, `b_digit = b - 48`
(0..9). Resto de la convención de `*` (operando dígito, resultado ASCII dígito):

- `(/ a b)` = `48 + (a_digit // b_digit)` si `b_digit != 0`, sino `48` (`'0'`).
- `(% a b)` = `48 + (a_digit %  b_digit)` si `b_digit != 0`, sino `48` (`'0'`).

Es consistente con `*` (dígito op dígito -> ASCII dígito) y con `= < >`
(comparaciones de dígitos). El dominio es operandos de un solo dígito; fuera
del dominio el comportamiento no está prometido (se registra, no se cuenta como
aprobado).

## Mecanismo en el guest (diseño)

En `eval_binop_regs` el compilador ya calcula `a_num = a - 48` y `b_num = b - 48`
(dígitos, 4 trits). Se añade una ruta `divmod`:

```
r = a_num; q = 0
repetir hasta 9 veces:            # cota: a_digit <= 9
    diff = r - b_num               # (mod 81, low 4 trits)
    geq  = NOT( r < b_num )        # broadcast_t3_is2(diff) -> NOT
    r    = geq ? diff : r          # mux
    q    = geq ? q+1 : q           # mux
resultado_div = 48 + q            # ASCII dígito
resultado_mod = 48 + r
```

Ninguna tabla de respuestas precalculada: la división es resta repetida
ejecutada por compuertas CRAZY en la VM. Las cotas (9 vueltas) están derivadas
del dominio (a_digit ≤ 9), no del corpus.

## Corpus planificado

- Mínimos: `(/ 0 1)`, `(% 0 1)`, `(/ 5 0)`, `(% 5 0)` (divisor cero).
- Ordinarios: todas las parejas `a` en 0..9, `b` en 1..9 para `/` y `%`
  (90 casos cada una).
- Límite: `(/ 9 1)` (cuociente 9), `(/ 9 9)`, `(% 9 1)`, `(% 8 3)`.
- Composición: `(/ (+ 2 3) 2)`, `(% (* 3 3) 4)`, `(/ (- 9 4) 2)`, anidamiento.
- Entradas inválidas según el contrato: divisor cero, operandos no dígito
  (registrado, no contado como aprobado).
- Semilla reproducible: entradas aleatorias con semilla fija.

Se compara: referencia semántica pura (Python `//` y `%`) vs `bolge19` vs
`fast20`.
