"""Tests for H70: native fixed19 streaming depth-3 Mini-Lisp VM v11 (+#, ^ under StrictAlloc)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_v11 import build_lisp_v11, reference as v11_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def v11_artifact():
    artifact = build_lisp_v11(rounds=3)
    assert max(artifact.image) < 128
    assert len(artifact.image) < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h70_lisp_v11.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        (b"(# 7 2)(# 2 7)(# 5 5)(^ 3 8)(^ 4 4)", b"55010"),
        (b"(# (M 8 3) (m 2 5))(^ (/ 9 3) (% 8 5))", b"60"),
        (b"(D # 5)(C 9 _)(C 1 _)(D ^ 4)(C 4 _)(C 7 _)", b"544401"),
    ],
)
def test_h70_lisp_v11(v11_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = v11_artifact
    assert v11_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
