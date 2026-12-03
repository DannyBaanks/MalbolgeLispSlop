"""Tests for H110: native fixed19 streaming depth-3 Mini-Lisp VM v19 (+J, V -> 41 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_v19 import build_lisp_v19, reference as v19_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h110_lisp_v19_parallel() -> None:
    artifact = build_lisp_v19(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h110_lisp_v19.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Mod-10 add J and mod-10 sub V across wraparound and boundary cases
        (b"(J 3 4)(J 5 5)(J 8 9)(J 9 9)(V 7 2)(V 2 7)(V 0 9)(V 5 5)", b"70785510"),
        # Depth-3 nesting combining J/V with F/H/S/U and bool8 logic ops
        (b"(V (J 7 8) (F 3 9))(J (H 4 5) (S 6 8))(X 0 3)(E 2 5)(I 3 0)(B 3 4)", b"941100"),
        # User-defined closures with J and V
        (b"(D J 7)(C 6 _)(C 2 _)(D V 4)(C 1 _)(C 8 _)", b"739474"),
    ]
    for stdin, expected in cases:
        assert v19_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
