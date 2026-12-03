#!/usr/bin/env python3
"""H61: Independent fixed-3^19 ternary primitive oracle.

Self-contained specification reference for the fixed19 Malbolge variant
(bolge19 / pinned fast20.c). Does not import slopsynth or any VM binary.

Key invariants:
  - Word width: 19 trits, domain 0 .. 3**19 - 1 (END = 1,162,261,467).
  - CRAZY(a, d): tritwise CRAZY_TABLE[d_trit][a_trit] (a=acc, d=mem[D]).
  - ROTATE(x): rotates the low 18 trits right by 1 trit; top trit (trit 18)
    stays fixed (period 18, not 19).
  - EOF_VALUE: END - 1 (all 19 trits equal to 2, low byte 0xDA).
"""

from __future__ import annotations

END = 3**19
EOF_VALUE = END - 1
TRITS = 19

CRAZY_TABLE = (
    (1, 0, 0),
    (1, 0, 2),
    (2, 2, 1),
)


def _trits(value: int, trits: int) -> list[int]:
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
    """Tritwise CRAZY: result_i = CRAZY_TABLE[d_trit_i][a_trit_i]."""
    ta = _trits(a, trits)
    td = _trits(d, trits)
    return _from_trits([CRAZY_TABLE[td[i]][ta[i]] for i in range(trits)])


def rotate(x: int, trits: int = TRITS) -> int:
    """Rotate low (trits - 1) trits right by 1; top trit stays fixed."""
    if trits < 2:
        return x
    low_mod = 3 ** (trits - 1)
    low = x % low_mod
    return (low // 3) + (low % 3) * (3 ** (trits - 2)) + (x - low)


def crazy_table_check() -> bool:
    expected = {
        (0, 0): 1, (0, 1): 0, (0, 2): 0,
        (1, 0): 1, (1, 1): 0, (1, 2): 2,
        (2, 0): 2, (2, 1): 2, (2, 2): 1,
    }
    return all(CRAZY_TABLE[d][a] == expected[(d, a)] for d in range(3) for a in range(3))


def metamorphic() -> dict[str, bool]:
    samples = (0, 1, 2, 3, 27, 48, 80, 81, 255, 3**17, 3**18, 3**18 + 42, EOF_VALUE)
    rot18_id = True
    top_fixed = True
    for x in samples:
        cur = x
        top0 = x // (3**18)
        for _ in range(18):
            cur = rotate(cur)
            if cur // (3**18) != top0:
                top_fixed = False
        if cur != x:
            rot18_id = False
    return {
        "crazy_table": crazy_table_check(),
        "rotate_period_18": rot18_id,
        "rotate_fixes_top_trit": top_fixed,
        "eof_all_twos": all(t == 2 for t in _trits(EOF_VALUE, TRITS)),
        "eof_low_byte_da": (EOF_VALUE & 0xFF) == 0xDA,
    }


if __name__ == "__main__":
    checks = metamorphic()
    for k, ok in checks.items():
        print(f"{k}: {'PASS' if ok else 'FAIL'}")
    raise SystemExit(0 if all(checks.values()) else 1)
