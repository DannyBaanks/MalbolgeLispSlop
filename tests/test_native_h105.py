"""Tests for H105: native fixed19 streaming depth-3 Mini-Lisp VM v18 (+F, H -> 39 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_v18 import build_lisp_v18, reference as v18_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h105_lisp_v18_parallel() -> None:
    artifact = build_lisp_v18(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h105_lisp_v18.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Floor midpoint F and ceil midpoint H across 0..18 sums
        (b"(F 3 7)(F 3 4)(F 9 9)(F 0 0)(H 3 4)(H 8 9)(H 9 9)(H 0 1)", b"53904991"),
        # Depth-3 nesting combining F/H with S/U/arithmetic
        (b"(H (F 2 7) (U 9 4))(F (S 6 8) (H 0 5))", b"56"),
        # User-defined closures with F and H
        (b"(D F 8)(C 3 _)(C 9 _)(D H 5)(C 2 _)(C 8 _)", b"858547"),
    ]
    for stdin, expected in cases:
        assert v18_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
