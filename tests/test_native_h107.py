"""Tests for H107: native fixed19 2-digit (00..26) Ternary Field GF(27) Polynomial Algebra REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_gf27 import build_lisp_gf27, reference as gf27_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h107_lisp_gf27_parallel() -> None:
    artifact = build_lisp_gf27(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h107_lisp_gf27.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # GF(27) add/sub, xtime (9 = x^2 -> x^3 = x+2 = 5; 26 = 2+2x+2x^2 -> xtime = 22),
        # mul (9 * 3 = x^3 = 5; 17 * 22 = 3), square, Frobenius cube & ANS chaining (a * a^2 == a^3)
        (b"(+ 17 20)(- !! 20)(X 09 __)(X 26 __)(* 09 03)(* 17 22)(S 09 __)(C 09 __)(* 09 15)",
         b"071705220503151313"),
        # Degree (00->0, 02->0, 03->1, 09->2, 26->2), eval at x=1, Frobenius linearity (a+b)^3 = a^3 + b^3
        (b"(D 00 __)(D 02 __)(D 03 __)(D 09 __)(D 26 __)(E 26 __)(E 17 __)(+ 05 14)(C !! __)(C 05 __)(C 14 __)(+ 04 17)",
         b"000001020200021609041709"),
    ]
    for stdin, expected in cases:
        assert gf27_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
