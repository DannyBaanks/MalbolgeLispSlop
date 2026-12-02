"""Tests for H62: native fixed19 streaming depth-3 Mini-Lisp VM v9 (/, % under StrictAlloc)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_v9 import build_lisp_v9, reference as v9_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def v9_artifact():
    artifact = build_lisp_v9(rounds=3)
    assert max(artifact.image) < 128
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 15
    img_path = BUILD / "test_h62_lisp_v9.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        (b"(/ 9 2)(% 9 2)(/ 8 4)(% 8 4)(/ 5 0)(% 5 0)", b"412000"),
        (b"(/ (+ 4 5) 2)(% (* 3 3) 4)(/ (- 9 1) 3)", b"412"),
        (b"(D / 2)(C 9 _)(D % 3)(C 8 _)", b"2432"),
        (b"(P 3 _)(P 5 _)(T _ _)(K _ _)(K _ _)(K _ _)", b"355530"),
    ],
)
def test_h62_lisp_v9(v9_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = v9_artifact
    assert v9_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
