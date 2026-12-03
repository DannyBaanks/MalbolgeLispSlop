"""Tests for H85: native fixed19 streaming depth-3 Mini-Lisp VM v14 (+I, B -> 31 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_v14 import build_lisp_v14, reference as v14_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h85_lisp_v14_parallel() -> None:
    artifact = build_lisp_v14(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h85_lisp_v14.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Full truth tables for I (IMPLIES) and B (NAND)
        (b"(I 0 0)(I 0 5)(I 3 0)(I 3 5)(B 0 0)(B 0 5)(B 3 0)(B 3 5)", b"11011110"),
        # Depth-3 nesting combining I/B with X/E/L/G
        (b"(I (X 1 0) (B 1 0))(B (L 2 5) (G 5 2))", b"10"),
        # User-defined closures with I and B
        (b"(D I 0)(C 0 _)(C 4 _)(D B 5)(C 0 _)(C 2 _)", b"010510"),
    ]
    for stdin, expected in cases:
        assert v14_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
