"""Tests for H100: native fixed19 streaming depth-3 Mini-Lisp VM v17 (+S, U -> 37 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_v17 import build_lisp_v17, reference as v17_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h100_lisp_v17_parallel() -> None:
    artifact = build_lisp_v17(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h100_lisp_v17.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Saturating add S (min(9, a+b)) and clamped sub U (max(0, a-b))
        (b"(S 3 4)(S 7 8)(S 9 9)(S 0 0)(U 8 3)(U 3 8)(U 5 5)(U 0 9)", b"79905000"),
        # Depth-3 nesting combining S/U with arithmetic and logic
        (b"(U (S 6 7) (U 9 5))(S (U 2 7) (S 4 8))", b"59"),
        # User-defined closures with S and U
        (b"(D S 5)(C 2 _)(C 7 _)(D U 4)(C 9 _)(C 2 _)", b"579450"),
    ]
    for stdin, expected in cases:
        assert v17_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
