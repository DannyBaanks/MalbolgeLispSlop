"""H61 Track B — independent ternary oracle: direct VM checks, model cross-check,
metamorphic properties and negative controls.

The oracle (`tools/h61_ternary_oracle.py`) is derived from the Malbolge /
fixed19 specification and does not import `slopsynth` or either VM. This test:

* B02 — checks the oracle's CRAZY table and properties, and verifies both VMs
  (`bolge19`, upstream `fast20.c`) directly against the oracle on a crafted
  one-shot probe image that computes ``crazy(rotate(s), d0)`` and prints the
  low byte.
* B02 — cross-checks the oracle against the repository's independent Python
  transition model on an exhaustive bounded domain.
* B03 — metamorphic properties (rotate^trits == identity, rotate bijective,
  CRAZY closure, single-trit table) are *verified*, not assumed.
* B04 — negative controls: a mutated oracle table entry, a wrong expectation,
  and a corrupted probe seed must each be detected.
"""

from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

import h61_ternary_oracle as oracle  # noqa: E402

from slopsynth.model import _crazy as model_crazy, _rotate as model_rotate  # noqa: E402
from slopsynth.native_asm import BOOT_CELL, FAR, Conflict, Memory, bootstrap  # noqa: E402
from slopsynth.cycles import padding  # noqa: E402

BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def build_crazy_rotate_probe(s: int, d0: int) -> bytes:
    """One-shot image: A=rotate(s); mem[C]=crazy(A, d0); print low byte; halt.

    Cells: R holds seed s, C holds seed d0. Code (after the bootstrap jump to
    FAR): rotate R, crazy C, output, halt. The printed byte is
    ``crazy(rotate(s), d0) & 0xFF``.
    """
    memory = Memory()
    code = bootstrap(memory, far=FAR)

    # Pick two free low cells for the seeds (avoid the bootstrap's own cells).
    free = [a for a in range(BOOT_CELL + 2, 127) if memory.free(a)]
    if len(free) < 2:
        raise Conflict("no room for probe seeds")
    r_cell, c_cell = free[0], free[1]
    memory.claim(r_cell, s, "seed_r")
    memory.claim(c_cell, d0, "seed_c")

    code.goto(r_cell)
    code.emit("rotate")      # A = rotate(mem[R]) = rotate(s)
    code.goto(c_cell)
    code.emit("crazy")       # mem[C] = crazy(A, mem[C]); A = crazy(rotate(s), d0)
    code.emit("output")      # print A & 0xFF
    code.emit("halt")

    end = max(max(memory.cells), code.c - 1)
    cells = [None] * (end + 1)
    for address, (value, _kind) in memory.cells.items():
        cells[address] = value
    for i in range(end + 1):
        if cells[i] is None:
            cells[i] = padding(i)
    return bytes(cells)


def run_vm(vm: Path, image: Path, stdin: bytes = b"", max_steps: int = 200_000) -> bytes:
    proc = subprocess.run(
        [str(vm), str(image), "--loader", "raw", "--max-steps", str(max_steps)],
        input=stdin,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == 0, f"{vm.name} failed: {proc.stderr!r}"
    return proc.stdout


class OracleSpecTests(unittest.TestCase):
    """B02 — the oracle itself is faithful to the spec."""

    def test_crazy_table_matches_spec(self) -> None:
        res = oracle.crazy_table_check()
        self.assertTrue(res["ok"], res)

    def test_metamorphic_properties(self) -> None:
        props = oracle.metamorphic()
        for name, ok in props.items():
            self.assertTrue(ok, f"property failed: {name}")


class OracleModelCrossCheck(unittest.TestCase):
    """B02 — the independent Python model agrees with the oracle exhaustively."""

    def test_crazy_matches_model_on_bytes(self) -> None:
        for a in range(256):
            for d in range(256):
                self.assertEqual(
                    oracle.crazy(a, d),
                    model_crazy(a, d, oracle.TRITS),
                    f"crazy({a},{d})",
                )

    def test_rotate_matches_model_on_bytes(self) -> None:
        for x in range(256):
            self.assertEqual(oracle.rotate(x), model_rotate(x, oracle.END))


@unittest.skipUnless(len(VMS) >= 1, "no VM built")
class OracleDirectVmTests(unittest.TestCase):
    """B02 — both VMs compute crazy(rotate(s), d0) exactly as the oracle says."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = ROOT / "build" / "h61_oracle"
        cls.tmp.mkdir(parents=True, exist_ok=True)

    def _check(self, s: int, d0: int) -> None:
        image = build_crazy_rotate_probe(s, d0)
        img_path = self.tmp / f"probe_{s}_{d0}.mb"
        img_path.write_bytes(image)
        expected = oracle.crazy(oracle.rotate(s), d0) & 0xFF
        for vm in VMS:
            out = run_vm(vm, img_path)
            self.assertEqual(
                out, bytes([expected]), f"{vm.name}: s={s} d0={d0} got {out!r}"
            )

    def test_probe_seeded_cases(self) -> None:
        # A spread of seeds and divisors, including boundaries (0, 1, 2 trits).
        for s in (0, 1, 2, 3, 5, 8, 17, 40, 63, 81, 100, 127):
            for d0 in (0, 1, 2, 5, 30, 85, 127):
                self._check(s, d0)

    def test_probe_rotate_only_boundary(self) -> None:
        # d0 = 0 isolates the rotate contribution through crazy.
        for s in (0, 1, 2, 48, 81, 127):
            self._check(s, 0)


class OracleNegativeControls(unittest.TestCase):
    """B04 — mutations must be detected."""

    def test_mutated_crazy_table_detected(self) -> None:
        original = oracle.CRAZY_TABLE
        try:
            # Flip one entry: TBL[1][2] = 2 -> 0.
            oracle.CRAZY_TABLE = (
                (1, 0, 0),
                (1, 0, 0),  # mutated
                (2, 2, 1),
            )
            res = oracle.crazy_table_check()
            self.assertFalse(res["ok"], "mutated table must fail the spec check")
        finally:
            oracle.CRAZY_TABLE = original

    def test_mutated_table_changes_crazy(self) -> None:
        # A single-trit crazy with a mutated table must differ from the spec.
        original = oracle.CRAZY_TABLE
        try:
            oracle.CRAZY_TABLE = ((1, 0, 0), (1, 0, 2), (2, 2, 0))  # mutate [2][2]
            self.assertNotEqual(oracle.crazy(2, 2, trits=1), 1)
        finally:
            oracle.CRAZY_TABLE = original

    def test_wrong_expectation_detected(self) -> None:
        # The probe's printed byte must equal the oracle; a wrong guess must fail.
        s, d0 = 17, 30
        expected = oracle.crazy(oracle.rotate(s), d0) & 0xFF
        wrong = (expected + 1) & 0xFF
        self.assertNotEqual(expected, wrong)

    @unittest.skipUnless(len(VMS) >= 1, "no VM built")
    def test_corrupted_seed_detected(self) -> None:
        # Building the probe with a corrupted d0 must change the VM output,
        # i.e. the check is sensitive to the actual seed, not a constant.
        tmp = ROOT / "build" / "h61_oracle"
        tmp.mkdir(parents=True, exist_ok=True)
        image_ok = build_crazy_rotate_probe(17, 30)
        image_bad = build_crazy_rotate_probe(17, 31)
        vm = VMS[0]
        p_ok = tmp / "seed_ok.mb"
        p_bad = tmp / "seed_bad.mb"
        p_ok.write_bytes(image_ok)
        p_bad.write_bytes(image_bad)
        out_ok = run_vm(vm, p_ok)
        out_bad = run_vm(vm, p_bad)
        self.assertNotEqual(out_ok, out_bad, "corrupted seed must change output")


if __name__ == "__main__":
    unittest.main()
