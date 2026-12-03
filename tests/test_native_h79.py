"""Tests for H79: native fixed19 Programmable 4-State DFA / Moore Machine VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_dfa4 import build_lisp_dfa4, reference as dfa4_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h79_lisp_dfa4_parallel() -> None:
    artifact = build_lisp_dfa4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h79_lisp_dfa4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Program binary mod-3 DFA:
    #   delta(0,0)=0, delta(0,1)=1, delta(1,0)=2, delta(1,1)=0, delta(2,0)=1, delta(2,1)=2
    #   accept state 0 (divisible by 3)
    prog_mod3 = (
        b"(0 0 0)(1 0 1)(0 1 2)(1 1 0)(0 2 1)(1 2 2)(a 0 1)"
        # Feed 6 = 110_2 (divisible by 3 -> state 0, accept=1)
        b"(r 0 _)(s 1 _)(s 1 _)(s 0 _)(q _ _)"
        # Feed 5 = 101_2 (5 % 3 = 2 -> state 2, accept=0)
        b"(r 0 _)(s 1 _)(s 0 _)(s 1 _)(q _ _)(p _ _)"
    )

    # Program "contains 101" 4-state DFA (state 3 = absorbing accept):
    #   0 --1--> 1 --0--> 2 --1--> 3 (accept)
    prog_101 = (
        b"(0 0 0)(1 0 1)(0 1 2)(1 1 1)(0 2 0)(1 2 3)(0 3 3)(1 3 3)(a 3 1)"
        # "1010" -> reaches state 3, accept=1
        b"(r 0 _)(s 1 _)(s 0 _)(s 1 _)(s 0 _)(q _ _)"
        # "1001" -> ends in state 1, accept=0
        b"(r 0 _)(s 1 _)(s 0 _)(s 0 _)(s 1 _)(q _ _)"
    )

    cases = [
        (b"", b""),
        (b"\x00", b""),
        (prog_mod3, dfa4_ref(prog_mod3)),
        (prog_101, dfa4_ref(prog_101)),
    ]
    assert dfa4_ref(prog_mod3).endswith(b"01001012202")
    assert dfa4_ref(prog_101).endswith(b"012331012010")

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
