"""Tests for H93: native fixed19 4-Slot LRU (Least Recently Used) Cache Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_lru4 import build_lisp_lru4, reference as lru_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h93_lisp_lru4_parallel() -> None:
    artifact = build_lisp_lru4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h93_lisp_lru4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Fill 4 entries (A=1, B=2, C=3, D=4); get A promotes A to MRU (LRU becomes B); put E=5 evicts B
        (b"(p A 1)(p B 2)(p C 3)(p D 4)(m _ _)(l _ _)(g A _)(m _ _)(l _ _)(p E 5)(h B _)(h A _)(c _ _)",
         b"1234411125014"),
        # Update existing key in place + ANS (!) + clear
        (b"(p K 7)(p L 8)(p K 9)(m _ _)(l _ _)(g L _)(p M !)(m _ _)(l _ _)(x _ _)(c _ _)(m _ _)(l _ _)",
         b"7899888890000"),
    ]
    for stdin, expected in cases:
        assert lru_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
