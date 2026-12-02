"""Tests for H61: StrictAlloc ownership/generation/leak invariants and fixed19 ternary VM oracle."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from slopsynth.cycles import padding
from slopsynth.model import _crazy as model_crazy, _rotate as model_rotate
from slopsynth.native_asm import BOOT_CELL, Memory, bootstrap
from slopsynth.strict_alloc import AllocViolation, StrictAlloc
from tools import h61_ternary_oracle as oracle

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]
POOL = list(range(10, 20))
RESERVED = {15}


def _build_crazy_rotate_probe(s: int, d0: int) -> bytes:
    """One-shot fixed19 image: A=rotate(s); mem[C]=crazy(A, d0); output; halt."""
    memory = Memory()
    code = bootstrap(memory, far=26 * 81)
    free = [a for a in range(BOOT_CELL + 2, 127) if memory.free(a)]
    r_cell, c_cell = free[0], free[1]
    memory.claim(r_cell, s, "seed_r")
    memory.claim(c_cell, d0, "seed_c")
    code.goto(r_cell)
    code.emit("rotate")
    code.goto(c_cell)
    code.emit("crazy")
    code.emit("output")
    code.emit("halt")
    end = max(max(memory.cells), code.c - 1)
    cells = [memory.cells[i][0] if i in memory.cells else padding(i) for i in range(end + 1)]
    return bytes(cells)


def _run_vm(vm: Path, image: Path) -> bytes:
    cmd = [str(vm), str(image)]
    if vm.name == "bolge19":
        cmd += ["--loader", "raw", "--max-steps", "200000"]
    proc = subprocess.run(cmd, input=b"", capture_output=True, timeout=60)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


class StrictAllocTests(unittest.TestCase):
    def _fresh(self) -> StrictAlloc:
        return StrictAlloc(POOL, RESERVED, strict=True)

    def _expect(self, fn, kind: str) -> AllocViolation:
        with self.assertRaises(AllocViolation) as ctx:
            fn()
        self.assertEqual(ctx.exception.kind, kind)
        return ctx.exception

    def test_alloc_copy_consume_drop(self) -> None:
        sa = self._fresh()
        h1 = sa.alloc_handle("src")
        self.assertTrue(sa.is_live(h1))
        h2 = sa.copy(h1, site="cp")
        self.assertTrue(sa.is_live(h1))
        self.assertTrue(sa.is_live(h2))
        self.assertNotEqual(h1.address, h2.address)
        # In-place copy into LIVE dst preserves ownership
        sa.copy(h1, dst=h2, site="inplace")
        sa.consume(h1, site="done1")
        self.assertFalse(sa.is_live(h1))
        sa.drop(h2, site="done2")
        self.assertFalse(sa.is_live(h2))

    def test_use_after_free_and_double_drop(self) -> None:
        sa = self._fresh()
        h = sa.alloc_handle("uaf")
        sa.drop(h, site="d1")
        self._expect(lambda: sa.drop(h, site="d2"), "USE_AFTER_FREE")
        self._expect(lambda: sa.consume(h, site="c"), "USE_AFTER_FREE")
        self._expect(lambda: sa.borrow(h, site="b"), "USE_AFTER_FREE")

    def test_stale_handle_rejected_across_ops(self) -> None:
        sa = self._fresh()
        h1 = sa.alloc_handle("gen0")
        sa.drop(h1, site="drop0")
        h2 = sa.alloc_handle("gen1")
        self.assertEqual(h1.address, h2.address)
        self.assertEqual(h2.generation, h1.generation + 1)
        self.assertFalse(sa.is_live(h1))
        self.assertTrue(sa.is_live(h2))
        self._expect(lambda: sa.borrow(h1, site="b"), "STALE_HANDLE")
        self._expect(lambda: sa.copy(h1, site="cp_src"), "STALE_HANDLE")
        self._expect(lambda: sa.copy(h2, dst=h1, site="cp_dst"), "STALE_HANDLE")
        self._expect(lambda: sa.consume(h1, site="cons"), "STALE_HANDLE")
        self._expect(lambda: sa.drop(h1, site="drp"), "STALE_HANDLE")

    def test_reserved_and_pool_exhaustion(self) -> None:
        sa = self._fresh()
        handles = [sa.alloc_handle("fill") for _ in range(len(POOL) - 1)]
        self.assertNotIn(15, {h.address for h in handles})
        self._expect(lambda: sa.alloc_handle("overflow"), "POOL_EXHAUSTED")
        self._expect(lambda: sa.consume(15, site="res"), "RESERVED_CONSUME")
        self._expect(lambda: sa.copy(handles[0], dst=15, site="rdst"), "RESERVED_DST")
        self._expect(lambda: sa.reserve(handles[0].address, site="rlive"), "RESERVE_LIVE")

    def test_scope_leak_detection_and_keep(self) -> None:
        sa = self._fresh()
        perm = sa.mark_live(99, owner="perm")
        self.assertTrue(sa.is_live(perm))

        # Returning kept handle succeeds
        with sa.scope("good_fn") as sc:
            tmp = sa.alloc_handle("tmp")
            out = sa.alloc_handle("out")
            sa.drop(tmp, site="tmp")
            sc.keep(out)
        sa.drop(out, site="caller")

        # Forgetting to drop a scratch reg raises LEAK
        def leaky() -> None:
            with sa.scope("bad_fn") as sc:
                _leaked = sa.alloc_handle("leaked")
                out2 = sa.alloc_handle("out2")
                sc.keep(out2)

        self._expect(leaky, "LEAK")


class TernaryOracleTests(unittest.TestCase):
    def test_oracle_spec_and_metamorphic(self) -> None:
        for name, ok in oracle.metamorphic().items():
            self.assertTrue(ok, f"metamorphic check failed: {name}")

    def test_oracle_matches_model_exhaustively_on_bytes(self) -> None:
        for x in range(256):
            self.assertEqual(oracle.rotate(x), model_rotate(x, oracle.END))
        for a in range(0, 256, 3):
            for d in range(0, 256, 3):
                self.assertEqual(oracle.crazy(a, d), model_crazy(a, d, oracle.TRITS))

    @unittest.skipUnless(len(VMS) >= 1, "no VM built")
    def test_direct_vm_crazy_rotate_probes(self) -> None:
        out_dir = BUILD / "h61_oracle"
        out_dir.mkdir(parents=True, exist_ok=True)
        cases = [(0, 0), (1, 0), (2, 1), (17, 30), (48, 85), (81, 0), (127, 127)]
        for s, d0 in cases:
            img = out_dir / f"probe_{s}_{d0}.mb"
            img.write_bytes(_build_crazy_rotate_probe(s, d0))
            expected = bytes([oracle.crazy(oracle.rotate(s), d0) & 0xFF])
            for vm in VMS:
                self.assertEqual(_run_vm(vm, img), expected, f"{vm.name} s={s} d0={d0}")


if __name__ == "__main__":
    unittest.main()
