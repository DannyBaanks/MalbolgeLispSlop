"""Tests for H95: native fixed19 streaming depth-3 Mini-Lisp VM v16 (+W, Z -> 35 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_v16 import build_lisp_v16, reference as v16_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h95_lisp_v16_parallel() -> None:
    artifact = build_lisp_v16(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h95_lisp_v16.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Full truth tables for W (CIMP: b -> a) and Z (CNIF: !a && b)
        (b"(W 0 0)(W 0 5)(W 3 0)(W 3 5)(Z 0 0)(Z 0 5)(Z 3 0)(Z 3 5)", b"10110100"),
        # Depth-3 nesting combining W/Z with R/Y/I/B
        (b"(W (Z 0 3) (R 0 0))(Z (W 0 5) (Y 4 0))", b"11"),
        # User-defined closures with W and Z
        (b"(D W 5)(C 0 _)(C 3 _)(D Z 5)(C 0 _)(C 3 _)", b"501510"),
    ]
    for stdin, expected in cases:
        assert v16_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
