"""Tests for H77: native fixed19 4-Register RISC / ALU & Conditional-Move Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_risc4 import build_lisp_risc4, reference as risc4_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h77_lisp_risc4_parallel() -> None:
    artifact = build_lisp_risc4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 28
    img_path = BUILD / "test_h77_lisp_risc4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Load, add, sub, zero flag, read
        (b"(l 0 3)(l 1 4)(+ 0 1)(- 0 1)(f _ _)(l 2 0)(f _ _)", b"3473001"),
        # Swap and move + ANS chaining
        (b"(l 0 2)(l 1 7)(w 0 1)(g 0 _)(g 1 _)(m 2 0)(l 3 !)(g 3 _)", b"27772777"),
        # Compare equal + conditional moves (cmoveq 'c' and cmovne 'n')
        (b"(l 0 5)(l 1 5)(l 2 9)(e 0 1)(c 3 2)(n 3 0)(g 3 _)(l 1 6)(e 0 1)(c 3 0)(n 3 1)(g 3 _)", b"559199960966"),
    ]
    for stdin, expected in cases:
        assert risc4_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
