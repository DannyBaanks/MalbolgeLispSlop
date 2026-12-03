"""Tests for H99: native fixed19 2-digit (00..63) Finite Field GF(2^6) Polynomial Algebra REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_gf64 import build_lisp_gf64, reference as gf64_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h99_lisp_gf64_parallel() -> None:
    artifact = build_lisp_gf64(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h99_lisp_gf64.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # GF(2^6) add, xtime (x^5 * x = x+1 = 3), mul (x^5 * x^5 = x^4*(x+1) = x^5+x^4 = 48? wait: x^10 mod x^6+x+1 = x^5+x^4=48)
        # Plus square (02^2 = 04, 08^2 = x^6 = 03) and ANS chaining
        (b"(+ 45 27)(X 32 __)(* 32 02)(* 32 32)(S 08 __)(* !! 21)",
         b"540303480363"),
        # Degree (32->5, 01->0, 00->0), parity (63->0, 07->1), and Frobenius identity (a+b)^2 = a^2 + b^2
        (b"(D 32 __)(D 01 __)(D 00 __)(P 63 __)(P 07 __)(+ 19 25)(S !! __)",
         b"05000000011007"),
    ]
    for stdin, expected in cases:
        assert gf64_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
