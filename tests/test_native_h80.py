"""Tests for H80: native fixed19 streaming depth-3 Mini-Lisp VM v13 (+X, E -> 29 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_v13 import build_lisp_v13, reference as v13_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h80_lisp_v13_parallel() -> None:
    artifact = build_lisp_v13(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h80_lisp_v13.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Full truth tables for X (XOR) and E (XNOR/IFF)
        (b"(X 0 0)(X 0 5)(X 3 0)(X 3 5)(E 0 0)(E 0 5)(E 3 0)(E 3 5)", b"01101001"),
        # Depth-3 nesting combining X/E with L/G/#/%
        (b"(X (L 2 5) (G 2 5))(E (# 4 4) (% 6 3))", b"11"),
        # User-defined closures with X and E
        (b"(D X 0)(C 0 _)(C 7 _)(D E 1)(C 0 _)(C 4 _)", b"001101"),
    ]
    for stdin, expected in cases:
        assert v13_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
