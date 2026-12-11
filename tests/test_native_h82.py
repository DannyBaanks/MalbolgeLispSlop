"""Tests for H82: native fixed19 2-digit (00..80) LCG PRNG & Polynomial Evaluator REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_lcg80 import build_lisp_lcg80, reference as lcg80_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h82_lisp_lcg80_parallel() -> None:
    artifact = build_lisp_lcg80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h82_lisp_lcg80.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Full-period-81 Hull-Dobell LCG: x_{n+1} = (10*x_n + 1) mod 81
    lcg_stream = b"(A 10 01)(S 00 __)(N __ __)(N __ __)(N __ __)(N __ __)(G __ __)"
    # Affine & quadratic Horner eval: 2*x^2 + 3*x + 5 at x=4 => 32+12+5=49, linear 7*4+2=30
    poly_stream = b"(A 01 05)(S 04 __)(P 07 02)(E 02 03)(S !! __)(G __ __)"

    cases = [
        (b"", b""),
        (b"\x00", b""),
        (lcg_stream, lcg80_ref(lcg_stream)),
        (poly_stream, lcg80_ref(poly_stream)),
    ]
    assert lcg80_ref(lcg_stream) == b"11000111305858"
    assert lcg80_ref(poly_stream) == b"060430494949"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
