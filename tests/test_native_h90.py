"""Tests for H90: native fixed19 streaming depth-3 Mini-Lisp VM v15 (+R, Y -> 33 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_v15 import build_lisp_v15, reference as v15_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h90_lisp_v15_parallel() -> None:
    artifact = build_lisp_v15(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h90_lisp_v15.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Full truth tables for R (NOR) and Y (NIF: a && !b)
        (b"(R 0 0)(R 0 5)(R 3 0)(R 3 5)(Y 0 0)(Y 0 5)(Y 3 0)(Y 3 5)", b"10000010"),
        # Depth-3 nesting combining R/Y with I/B/X/E
        (b"(R (Y 0 1) (B 1 1))(Y (I 0 0) (R 1 0))", b"11"),
        # User-defined closures with R and Y
        (b"(D R 0)(C 0 _)(C 5 _)(D Y 0)(C 0 _)(C 7 _)", b"010001"),
    ]
    for stdin, expected in cases:
        assert v15_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
