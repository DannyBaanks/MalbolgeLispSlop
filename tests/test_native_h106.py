"""Tests for H106: native fixed19 4-Slot Bidirectional Map (Bijection) Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_bimap4 import build_lisp_bimap4, reference as bimap_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h106_lisp_bimap4_parallel() -> None:
    artifact = build_lisp_bimap4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h106_lisp_bimap4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Insert 4 bijection pairs, reject 5th, overwrite conflicting (A,2) evicting both (A,1) and (B,2)
    c1 = b"(p A 1)(p B 2)(p C 3)(p D 4)(p E 5)(f B _)(r 3 _)(p A 2)(c _ _)(f B _)(r 1 _)(r 2 _)"
    # Delete by key (d), delete by value (e), ANS chaining, and clear
    c2 = b"(p K 7)(p L 8)(f K _)(r ! _)(d K _)(f K _)(e 8 _)(e 8 _)(c _ _)(p M 9)(x _ _)(c _ _)"
    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, bimap_ref(c1)),
        (c2, bimap_ref(c2)),
    ]
    assert bimap_ref(c1) == b"111102C1300A"
    assert bimap_ref(c2) == b"117K10100100"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
