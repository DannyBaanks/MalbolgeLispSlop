"""H64-C02 — unit tests for the strict register allocator.

Small fixtures verifying the ownership contract:
- alloc marks LIVE
- copy preserves source
- consume exactly once
- double consume rejected
- double drop rejected
- use-after-free rejected
- legitimate reuse
- stale handle (generation) rejected
- leak detection
- explicit pool exhaustion

Written as unittest.TestCase so `python3 -m unittest discover` (used by CI)
actually executes them.
"""

import os
import sys
import unittest
from contextlib import contextmanager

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


def expect_violation_scope(sa, kind):
    """Context manager: entering sa.scope() must raise `kind` on exit."""
    @contextmanager
    def _cm():
        try:
            with sa.scope("ctx"):
                yield
        except AllocViolation as e:
            assert e.kind == kind, f"expected {kind}, got {e.kind}: {e}"
            return
        raise AssertionError(f"expected violation {kind}, but none raised")
    return _cm()


class StrictAllocTests(unittest.TestCase):

    def test_alloc_marks_live(self):
        sa = fresh()
        r = sa.alloc(site="t1")
        self.assertTrue(sa.is_live(r))
        self.assertNotIn(r, sa.snapshot()["free"])

    def test_copy_preserves_source(self):
        sa = fresh()
        src = sa.alloc(site="src")
        dst = sa.alloc(site="dst")
        sa.copy(src, dst=dst, site="cp")
        # source still LIVE (non-consuming)
        self.assertTrue(sa.is_live(src))
        self.assertTrue(sa.is_live(dst))

    def test_consume_once(self):
        sa = fresh()
        r = sa.alloc(site="c")
        sa.consume(r, site="c")
        self.assertFalse(sa.is_live(r))

    def test_double_consume_rejected(self):
        sa = fresh()
        r = sa.alloc(site="dc")
        sa.consume(r, site="dc")
        expect_violation(lambda: sa.consume(r, site="dc2"), "USE_AFTER_FREE")

    def test_double_drop_rejected(self):
        sa = fresh()
        r = sa.alloc(site="dd")
        sa.drop(r, site="dd")
        expect_violation(lambda: sa.drop(r, site="dd2"), "USE_AFTER_FREE")

    def test_use_after_free_rejected(self):
        sa = fresh()
        r = sa.alloc(site="uaf")
        sa.drop(r, site="uaf")
        expect_violation(lambda: sa.borrow(r, site="uaf2"), "USE_AFTER_FREE")

    def test_legitimate_reuse(self):
        sa = fresh()
        r1 = sa.alloc(site="reuse")
        sa.drop(r1, site="reuse")
        r2 = sa.alloc(site="reuse2")
        self.assertEqual(r1, r2, "reuse should return the same physical cell")
        self.assertTrue(sa.is_live(r2))
        # generation must have advanced (stale handle detection)
        self.assertGreaterEqual(sa.cells[r2].generation, 1)

    def test_stale_handle_rejected(self):
        """A handle (address, generation) from a previous generation must not
        be usable after the cell was reused."""
        sa = fresh()
        r = sa.alloc(site="gen1")
        old_gen = sa.cells[r].generation
        sa.drop(r, site="gen1")
        r2 = sa.alloc(site="gen2")  # same cell, new generation
        self.assertEqual(r2, r)
        self.assertGreater(sa.cells[r2].generation, old_gen)
        # the physical cell is LIVE, so a plain borrow/copy.src is legal
        sa.borrow(r2, site="ok-borrow")
        # but the OLD generation handle must be rejected as stale
        expect_violation(lambda: sa.borrow(r2, site="stale", expect_gen=old_gen),
                         "STALE_HANDLE")
        expect_violation(lambda: sa.consume(r2, site="stale", expect_gen=old_gen),
                         "STALE_HANDLE")

    def test_leak_detected(self):
        """A scratch cell left LIVE at scope exit is a leak."""
        sa = fresh()
        with expect_violation_scope(sa, "LEAK"):
            r = sa.alloc(site="leak")
            sa.borrow(r, site="keep")
            # no drop -> leaked at scope exit

    def test_reserved_never_scratch(self):
        sa = fresh()
        allocated = {sa.alloc(site="x") for _ in range(len(POOL) - 1)}
        self.assertNotIn(15, allocated)
        # exhausting should fail cleanly
        expect_violation(lambda: sa.alloc(site="overflow"), "POOL_EXHAUSTED")

    def test_reserve_live_rejected(self):
        sa = fresh()
        r = sa.alloc(site="rl")
        expect_violation(lambda: sa.reserve(r, site="rl"), "RESERVE_LIVE")

    def test_peak_tracking(self):
        sa = fresh()
        for _ in range(5):
            sa.alloc(site="peak")
        self.assertEqual(sa.peak, 5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
