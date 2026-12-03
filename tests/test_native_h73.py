"""Tests for H73: native fixed19 2-digit (00..80) Fibonacci, Lucas & Modular Power REPL."""

from __future__ import annotations

from pathlib import Path

import pytest

from slopsynth.native_lisp_fib80 import build_lisp_fib80, reference as fib_ref
from slopsynth.zig_accel import run_dual_vm_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


@pytest.fixture(scope="module")
def fib80_artifact():
    artifact = build_lisp_fib80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h73_lisp_fib80.mb"
    artifact.write_image(img_path, prefer_zig=True)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        # Fibonacci mod 81: F(0)=0, F(1)=1, F(7)=13, F(10)=55, F(12)=144%81=63, F(15)=610%81=43
        (b"(F 00 00)(F 01 00)(F 07 00)(F 10 00)(F 12 00)(F 15 00)", b"000113556343"),
        # Lucas mod 81: L(0)=2, L(1)=1, L(6)=18, L(9)=76, L(11)=199%81=37
        (b"(L 00 00)(L 01 00)(L 06 00)(L 09 00)(L 11 00)", b"0201187637"),
        # Modular exponentiation mod 81 + ANS chaining + arithmetic:
        # 2^6=64, 5^3=125%81=44, 7^8%81=31, 3^4%81=00, 17^0=01, (F 06)=8 -> (E !! 02)=64
        (b"(E 02 06)(E 05 03)(E 07 08)(E 03 04)(E 17 00)(F 06 00)(E !! 02)", b"64443100010864"),
    ],
)
def test_h73_lisp_fib80(fib80_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = fib80_artifact
    assert fib_ref(stdin) == expected
    outputs = run_dual_vm_parallel(VMS, img_path, stdin)
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
