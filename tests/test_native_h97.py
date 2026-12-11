"""Tests for H97: native fixed19 2-digit (00..80) 7-Bit Binary Gray Code, Bit-Reversal & MSB/LSB REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_gray80 import build_lisp_gray80, reference as gray_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h97_lisp_gray80_parallel() -> None:
    artifact = build_lisp_gray80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h97_lisp_gray80.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Gray encode -> decode round-trip via ANS (!!): 42 -> 63 -> 42; 55 -> 44 -> 55; 80 -> 120%81=39
        (b"(G 42 __)(D !! __)(G 55 __)(D !! __)(G 80 __)(V 13 __)(V !! __)",
         b"63424455394413"),
        # MSB index (80->7, 32->6, 00->0), LSB power-of-2 (80->16, 40->8, 00->0), 6-bit NOT & half-swap
        (b"(M 80 __)(M 32 __)(M 00 __)(L 80 __)(L 40 __)(L 00 __)(N 42 __)(S 13 __)(S !! __)",
         b"070600160800214113"),
    ]
    for stdin, expected in cases:
        assert gray_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
