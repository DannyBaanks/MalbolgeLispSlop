"""Tests for H101: native fixed19 4-Slot Ordered Unique Set Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_oset4 import build_lisp_oset4, reference as oset_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h101_lisp_oset4_parallel() -> None:
    artifact = build_lisp_oset4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h101_lisp_oset4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    c1 = b"(i 5 _)(i 2 _)(i 5 _)(i 8 _)(i 4 _)(i 9 _)(c _ _)(k 0 _)(k 1 _)(k 2 _)(k 3 _)(r 5 _)(m 4 _)(m 7 _)"
    c2 = b"(i 7 _)(i 3 _)(i 9 _)(d 7 _)(d 7 _)(c _ _)(k 0 _)(k 1 _)(k 2 _)(i 1 _)(r ! _)(x _ _)(c _ _)(k 0 _)"
    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, oset_ref(c1)),
        (c2, oset_ref(c2)),
    ]
    assert oset_ref(c1) == b"11011042458210"
    assert oset_ref(c2) == b"11110239010000"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
