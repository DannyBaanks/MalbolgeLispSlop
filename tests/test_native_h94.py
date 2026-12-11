"""Tests for H94: native fixed19 2-digit (00..80) 7-Bit Binary Bitwise & Popcount ALU REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_bit7_80 import build_lisp_bit7, reference as bit7_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h94_lisp_bit7_parallel() -> None:
    artifact = build_lisp_bit7(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h94_lisp_bit7.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Bitwise AND, OR, XOR across full 7-bit range 00..80 (including 80 = 0b1010000, 63 = 0b0111111)
        (b"(& 80 63)(| 80 63)(^ 80 63)(& 77 53)(| 42 21)(^ !! 63)",
         b"164630056300"),
        # Popcount (63->6, 80->2, 00->0), shift right, shift left (mod 81), parity, ANS chaining
        (b"(P 63 __)(P 80 __)(P 00 __)(R 80 __)(R !! __)(L 50 __)(T 77 __)(T 80 __)",
         b"0602004020190100"),
    ]
    for stdin, expected in cases:
        assert bit7_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
