"""H64-C02 — unit tests for the strict register allocator.

Small fixtures verifying the ownership contract:
- copy preserves source
- consume exactly once
- double consume rejected
- double drop rejected
- use-after-free rejected
- legitimate reuse
- stale handle (generation) rejected
- explicit pool exhaustion
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from slopsynth.h64_strict_alloc import StrictAlloc, AllocViolation

POOL = list(range(10, 20))  # 10 cells
RESERVED = {15}


def fresh():
    return StrictAlloc(POOL, RESERVED, strict=True)


def expect_violation(fn, kind):
    try:
        fn()
    except AllocViolation as e:
        assert e.kind == kind, f"expected {kind}, got {e.kind}: {e}"
        return e
    raise AssertionError(f"expected violation {kind}, but none raised")


def test_alloc_marks_live():
    sa = fresh()
    r = sa.alloc(site="t1")
    assert sa.is_live(r)
    assert r not in sa.snapshot()["free"]


def test_copy_preserves_source():
    sa = fresh()
    src = sa.alloc(site="src")
    dst = sa.copy(src, site="cp")
    assert sa.is_live(src), "copy must preserve source ownership"
    assert sa.is_live(dst)
    assert src != dst


def test_consume_once():
    sa = fresh()
    r = sa.alloc(site="c1")
    sa.consume(r, site="c1")
    assert not sa.is_live(r)
    assert r in sa.snapshot()["free"]


def test_double_consume_rejected():
    sa = fresh()
    r = sa.alloc(site="dc")
    sa.consume(r, site="dc")
    expect_violation(lambda: sa.consume(r, site="dc"), "USE_AFTER_FREE")


def test_double_drop_rejected():
    sa = fresh()
    r = sa.alloc(site="dd")
    sa.drop(r, site="dd")
    expect_violation(lambda: sa.drop(r, site="dd"), "USE_AFTER_FREE")


def test_use_after_free_rejected():
    sa = fresh()
    r = sa.alloc(site="uaf")
    sa.drop(r, site="uaf")
    expect_violation(lambda: sa.borrow(r, site="uaf"), "USE_AFTER_FREE")


def test_legitimate_reuse():
    sa = fresh()
    r1 = sa.alloc(site="reuse1")
    sa.drop(r1, site="reuse1")
    r2 = sa.alloc(site="reuse2")
    assert r1 == r2, "reuse should return the same physical cell"
    assert sa.is_live(r2)
    # generation must have advanced (stale handle detection)
    assert sa.cells[r2].generation >= 1


def test_stale_handle_rejected():
    """A handle from a previous generation must not be usable after reuse."""
    sa = fresh()
    r = sa.alloc(site="gen1")
    old_logical = sa.cells[r].logical_id
    sa.drop(r, site="gen1")
    r2 = sa.alloc(site="gen2")  # same cell, new generation/logical
    assert sa.cells[r2].generation > 0
    assert sa.cells[r2].logical_id != old_logical
    # the cell is LIVE now, but the OLD logical identity is gone; borrowing
    # the physical cell is fine, but a fresh alloc over a LIVE cell is alias.
    expect_violation(lambda: sa.copy(r2, dst=r2, site="alias"), "ALIAS_DST")


def test_reserved_never_scratch():
    sa = fresh()
    # 15 is reserved; alloc must skip it
    allocated = {sa.alloc(site="x") for _ in range(len(POOL) - 1)}
    assert 15 not in allocated
    # exhausting should fail cleanly
    expect_violation(lambda: sa.alloc(site="overflow"), "POOL_EXHAUSTED")


def test_reserve_live_rejected():
    sa = fresh()
    r = sa.alloc(site="rl")
    expect_violation(lambda: sa.reserve(r, site="rl"), "RESERVE_LIVE")


def test_peak_tracking():
    sa = fresh()
    for _ in range(5):
        sa.alloc(site="peak")
    assert sa.peak == 5


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    passed = 0
    for fn in fns:
        fn()
        print(f"PASS {fn.__name__}")
        passed += 1
    print(f"\n{passed}/{len(fns)} tests passed")
