"""Tests for H86: native fixed19 4-Slot Key-Value Associative Map (Dict) Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_map4 import build_lisp_map4, reference as map4_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h86_lisp_map4_parallel() -> None:
    artifact = build_lisp_map4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 28
    img_path = BUILD / "test_h86_lisp_map4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Insert, update existing key, get, has-key, count
        (b"(p A 5)(p B 9)(p A 7)(g A _)(g B _)(g C _)(h B _)(h C _)(c _ _)", b"597790102"),
        # Delete, re-insert into freed slot, ANS chaining, clear
        (b"(p 1 4)(p 2 8)(d 1 _)(d 1 _)(c _ _)(p 3 !)(g 3 _)(h 1 _)(x _ _)(c _ _)", b"4810111000"),
    ]
    for stdin, expected in cases:
        assert map4_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
