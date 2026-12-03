"""Tests for H66: native fixed19 2x2 Matrix Algebra & Determinant Mini-Lisp VM."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_mat2 import build_lisp_mat2, reference as mat2_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def mat2_artifact():
    artifact = build_lisp_mat2(rounds=3)
    assert max(artifact.image) < 128
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 26
    img_path = BUILD / "test_h66_lisp_mat2.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        # Load A=[[2,1],[1,3]], trace=5, det=|2*3-1*1|=5, transpose -> [[2,1],[1,3]]
        (b"(a 0 2)(a 1 1)(a 2 1)(a 3 3)(t _ _)(D _ _)", b"211355"),
        # Load A=[[1,2],[3,4]], transpose -> [[1,3],[2,4]], det=|4-6|=2, read A[1], A[2]
        (b"(a 0 1)(a 1 2)(a 2 3)(a 3 4)(T _ _)(g 1 _)(g 2 _)(D _ _)", b"12341322"),
        # Matrix add + matrix mul: A=[[1,2],[0,1]], B=[[2,1],[1,3]]
        # A*B = [[4,7],[1,3]], then A+B = [[6,8],[2,6]]
        (
            b"(a 0 1)(a 1 2)(a 2 0)(a 3 1)"
            b"(b 0 2)(b 1 1)(b 2 1)(b 3 3)"
            b"(M _ _)(g 1 _)(g 2 _)(g 3 _)"
            b"(A _ _)(g 1 _)(g 2 _)(g 3 _)",
            b"1201211347136826",
        ),
        # ANS chaining: det(A) -> write into B[0], read B[0]
        (b"(a 0 3)(a 1 1)(a 2 2)(a 3 3)(D _ _)(b 0 !)(h 0 _)", b"3123777"),
    ],
)
def test_h66_lisp_mat2(mat2_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = mat2_artifact
    assert mat2_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
