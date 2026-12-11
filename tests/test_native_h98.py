"""Tests for H98: native fixed19 4-Node Disjoint-Set Union (Union-Find) Graph Connectivity VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_dsu4 import build_lisp_dsu4, reference as dsu_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h98_lisp_dsu4_parallel() -> None:
    artifact = build_lisp_dsu4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h98_lisp_dsu4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Start with 4 components; union(0,1), union(2,3); query, size, count; union(1,3) -> 1 component; duplicate union -> 0
        (b"(c _ _)(u 0 1)(u 2 3)(c _ _)(q 0 1)(q 0 2)(s 1 _)(u 1 3)(u 0 2)(c _ _)(s 3 _)(f 3 _)",
         b"411210210140"),
        # Reset to 4 components, ANS (!) find chaining
        (b"(u 2 0)(f 0 _)(u ! 3)(s 3 _)(q 0 3)(x _ _)(c _ _)(q 0 3)(s 0 _)",
         b"121314401"),
    ]
    for stdin, expected in cases:
        assert dsu_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
