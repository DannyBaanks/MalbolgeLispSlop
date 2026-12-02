#!/usr/bin/env python3
"""H61 Track B02 — independent, auditable ternary-primitive oracle.

This module is an oracle for the *fundamental ternary operations* of the
fixed-3^19 Malbolge variant used by MalbolgeLispSlop. It is deliberately
self-contained: it must NOT import `slopsynth`, the Zig VM, or `fast20.c`.
Everything here is derived from the Malbolge / fixed19 specification so that
it can be audited by reading it alone.

The variant (fixed-3^19, "bolge19" / upstream `fast20.c`) is characterised by:

* Word width: 19 trits per word. Domain: ``0 .. 3**19 - 1`` with
  ``END = 3**19 = 1162261467``.
* CRAZY (opcode ``crazy``): a tritwise binary operation. For each trit
  position ``i`` the result trit is ``CRAZY_TABLE[d_trit][a_trit]`` where
  ``a`` is the accumulator and ``d`` is the memory cell being written.
  ``CRAZY_TABLE`` is the classic Malbolge crazy table:

      | d\\a | 0 | 1 | 2 |
      |-----|---|---|---|
      |  0  | 1 | 0 | 0 |
      |  1  | 1 | 0 | 2 |
      |  2  | 2 | 2 | 1 |

* ROTATE (opcode ``rotate``): the **low 18 trits** are rotated one trit to the
  right and the **top trit (trit 18) is left fixed**. Equivalently, with
  ``b = x % 3**18``, lowest trit ``m = b % 3`` and ``q = b // 3``:
  ``rotate(x) = q + m * 3**17 + (x - b)``.

  NOTE (audit finding): this is *not* a full 19-trit rotation. The top trit is
  invariant, so ``rotate`` has period 18 on the low trits, not 19. A naive
  "rotate the whole 19-trit word" assumption is wrong for this variant and is
  refuted by direct execution against both VMs.
* EOF: reading past the end of stdin loads the accumulator with ``END - 1``
  (all 19 trits equal to 2). Its low byte is ``(END - 1) & 0xFF == 0xDA``.

The module exposes:

* ``CRAZY_TABLE``           — the full 3x3 trit table (spec).
* ``END``, ``EOF_VALUE``    — word domain and EOF sentinel.
* ``crazy(a, d, trits=19)`` — tritwise CRAZY over ``trits`` trits.
* ``rotate(x, trits=19)``   — trit rotate.
* ``crazy_table_check()``   — self-check that the table matches the spec.
* ``metamorphic()``         — property checks that hold for the spec
  (rotate^trits == identity, etc.) and are verified here, not assumed.

Run directly to execute the self-checks and print a report.
"""

from __future__ import annotations

# ── Specification constants (fixed-3^19) ──────────────────────────────────────
END = 3 ** 19                      # 1162261467 — number of addressable cells
EOF_VALUE = END - 1                # all-2 trits; loaded on EOF read
TRITS = 19

# Classic Malbolge CRAZY table, indexed [d_trit][a_trit].
CRAZY_TABLE = (
    (1, 0, 0),
    (1, 0, 2),
    (2, 2, 1),
)


def _trits(value: int, trits: int) -> list[int]:
    """Return the ``trits`` lowest trits of ``value`` (little-endian)."""
    out = []
    for _ in range(trits):
        out.append(value % 3)
        value //= 3
    return out


def _from_trits(trits: list[int]) -> int:
    value = 0
    place = 1
    for t in trits:
        value += place * t
        place *= 3
    return value


def crazy(a: int, d: int, trits: int = TRITS) -> int:
    """Tritwise CRAZY: for each trit, result = CRAZY_TABLE[d_trit][a_trit]."""
    a_trits = _trits(a, trits)
    d_trits = _trits(d, trits)
    res = [CRAZY_TABLE[d_trits[i]][a_trits[i]] for i in range(trits)]
    return _from_trits(res)


def rotate(x: int, trits: int = TRITS) -> int:
    """Rotate the low ``trits - 1`` trits one step right; top trit fixed.

    This matches the fixed19 variant (bolge19 / fast20.c): ``b = x % 3**18``,
    ``m = b % 3``, ``q = b // 3``, result ``= q + m * 3**17 + (x - b)``.
    """
    if trits < 2:
        return x
    low_width = trits - 1
    low = x % (3 ** low_width)
    m = low % 3
    q = low // 3
    return q + m * (3 ** (low_width - 1)) + (x - low)


def crazy_table_check() -> dict:
    """Verify CRAZY_TABLE is exactly the spec table (hard-coded expectations)."""
    expected = {
        (0, 0): 1, (0, 1): 0, (0, 2): 0,
        (1, 0): 1, (1, 1): 0, (1, 2): 2,
        (2, 0): 2, (2, 1): 2, (2, 2): 1,
    }
    ok = True
    for d in range(3):
        for a in range(3):
            if CRAZY_TABLE[d][a] != expected[(d, a)]:
                ok = False
    return {"ok": ok, "table": CRAZY_TABLE}


def metamorphic() -> dict:
    """Property checks that follow from the spec — verified, not assumed.

    Note: CRAZY is NOT assumed to be algebraically nice (no commutativity,
    no associativity, no identity). Only properties that can be derived from
    the tritwise table are checked.
    """
    results: dict[str, bool] = {}

    # rotate applied 18 times returns the original value (period 18 on low trits).
    def _rot18(x: int) -> int:
        for _ in range(18):
            x = rotate(x)
        return x

    results["rotate^18 == identity"] = all(
        _rot18(x) == x for x in range(0, 3 ** 6)
    )
    # The top trit (trit 18) is invariant under rotate: values with the top
    # trit set keep it set, and the low 18 trits rotate among themselves.
    results["rotate fixes top trit"] = all(
        (rotate(3 ** 18 + y) // (3 ** 18)) == 1
        for y in range(0, 3 ** 5)
    )
    # rotate is a permutation of the domain (bijective).
    results["rotate is a bijection"] = len({rotate(x) for x in range(3 ** 6)}) == 3 ** 6

    # CRAZY maps the full trit domain into the trit domain (closure).
    closure = all(
        0 <= crazy(a, d) < END
        for a in range(0, 3 ** 4)
        for d in range(0, 3 ** 4)
    )
    results["crazy closes on domain"] = closure

    # CRAZY on a single trit reproduces the table exactly.
    table_ok = all(
        crazy(a, d, trits=1) == CRAZY_TABLE[d][a]
        for d in range(3)
        for a in range(3)
    )
    results["crazy single-trit == table"] = table_ok

    # EOF sentinel: all trits 2, low byte 0xDA.
    results["eof value all-2 trits"] = _trits(EOF_VALUE, TRITS) == [2] * TRITS
    results["eof low byte 0xDA"] = (EOF_VALUE & 0xFF) == 0xDA

    return results


def _main() -> int:
    print("H61 ternary oracle — independent spec-derived reference")
    print(f"END = {END}, TRITS = {TRITS}, EOF_VALUE = {EOF_VALUE} (0x{EOF_VALUE & 0xFF:02X})")
    tbl = crazy_table_check()
    print(f"crazy_table_check: ok={tbl['ok']}")
    props = metamorphic()
    for name, ok in props.items():
        print(f"  {name}: {'PASS' if ok else 'FAIL'}")
    return 0 if tbl["ok"] and all(props.values()) else 1


if __name__ == "__main__":
    raise SystemExit(_main())
