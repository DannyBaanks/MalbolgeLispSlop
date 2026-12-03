"""Tests for H88: native fixed19 4-Cell Sorting Network & Order-Statistics VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_stats4 import build_lisp_stats4, reference as stats4_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h88_lisp_stats4_parallel() -> None:
    artifact = build_lisp_stats4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 28
    img_path = BUILD / "test_h88_lisp_stats4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Load [7, 2, 9, 2]: non-destructive order stats k=0..3, range=7, count(2)=2, original A[0]=7
        (b"(w 0 7)(w 1 2)(w 2 9)(w 3 2)(k 0 _)(k 1 _)(k 2 _)(k 3 _)(R _ _)(c 2 _)(g 0 _)", b"72922279727"),
        # In-place sort then reverse + ANS chaining
        (b"(w 0 8)(w 1 3)(w 2 5)(w 3 1)(s _ _)(g 1 _)(g 3 _)(r _ _)(g 0 _)(g 3 _)(c ! _)", b"83511388811"),
    ]
    for stdin, expected in cases:
        assert stats4_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
