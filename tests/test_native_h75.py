"""Tests for H75: native fixed19 streaming depth-3 Mini-Lisp VM v12 (+L, G -> 27 ops, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

import pytest

from slopsynth.native_lisp_v12 import build_lisp_v12, reference as v12_ref
from slopsynth.zig_accel import run_dual_vm_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


@pytest.fixture(scope="module")
def v12_artifact():
    artifact = build_lisp_v12(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h75_lisp_v12.mb"
    artifact.write_image(img_path, prefer_zig=True)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        (b"(L 2 5)(L 5 5)(L 7 5)(G 7 5)(G 5 5)(G 2 5)", b"110110"),
        (b"(L (# 8 3) (M 4 5))(G (/ 9 2) (% 8 3))", b"11"),
        (b"(D L 5)(C 5 _)(C 6 _)(D G 4)(C 3 _)(C 4 _)", b"510401"),
    ],
)
def test_h75_lisp_v12(v12_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = v12_artifact
    assert v12_ref(stdin) == expected
    outputs = run_dual_vm_parallel(VMS, img_path, stdin)
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
