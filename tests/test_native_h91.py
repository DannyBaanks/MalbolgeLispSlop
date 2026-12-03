"""Tests for H91: native fixed19 4-Slot Dual-Ended Priority Queue (Min-Max Heap) VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_pqueue4 import build_lisp_pqueue4, reference as pq_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h91_lisp_pqueue4_parallel() -> None:
    artifact = build_lisp_pqueue4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h91_lisp_pqueue4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Insert 7, 2, 9, 4; peek min/max; extract-min and extract-max in order
        (b"(i 7 _)(i 2 _)(i 9 _)(i 4 _)(c _ _)(m _ _)(M _ _)(p _ _)(P _ _)(c _ _)(p _ _)(P _ _)(c _ _)(p _ _)",
         b"72944292924700"),
        # Duplicate values + full-capacity overflow + ANS (!) re-insertion + clear
        (b"(i 5 _)(i 5 _)(i 1 _)(i 8 _)(i 3 _)(c _ _)(p _ _)(i ! _)(M _ _)(P _ _)(p _ _)(p _ _)(x _ _)(c _ _)(m _ _)",
         b"551834118815000"),
    ]
    for stdin, expected in cases:
        assert pq_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
