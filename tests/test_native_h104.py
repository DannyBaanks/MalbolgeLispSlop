"""Tests for H104: native fixed19 2-digit (00..80) Base-9 2D Vector & 2x2 Matrix Affine REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_affine80 import build_lisp_affine80, reference as affine_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h104_lisp_affine80_parallel() -> None:
    artifact = build_lisp_affine80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h104_lisp_affine80.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Identity det=01, T(23) -> 23; set M=[[2,1],[1,3]] (ab=2*9+1=19, cd=1*9+3=12) -> det=(6-1)%9=05
    # T(31 -> (3,4)): (2*3+4)%9=1, (3+12)%9=6 -> 9*1+6=15; D -> 05; R(15 -> (1,6)): (-6%9, 1)=(3,1) -> 28
    c1 = b"(D __ __)(T 23 __)(M 19 12)(T 31 __)(R !! __)(D __ __)"
    # Cross product X((2,3)=21, (4,5)=41) = (10-12)%9 = 7; S((2,3)=21, (4,5)=41) = (7,7) -> 70;
    # I resets M to identity -> 01, T(42) -> 42
    c2 = b"(M 19 12)(X 21 41)(S 21 41)(I __ __)(T 42 __)"
    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, affine_ref(c1)),
        (c2, affine_ref(c2)),
    ]
    assert affine_ref(c1) == b"012305152805"
    assert affine_ref(c2) == b"0507700142"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
