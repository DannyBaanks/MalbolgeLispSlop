"""Tests for H65: native fixed19 streaming depth-3 Mini-Lisp VM v10 (/, %, m, M under StrictAlloc)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_v10 import build_lisp_v10, reference as v10_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def v10_artifact():
    artifact = build_lisp_v10(rounds=3)
    assert max(artifact.image) < 128
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 15
    img_path = BUILD / "test_h65_lisp_v10.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        (b"(m 7 3)(M 7 3)(m 2 9)(M 2 9)(m 5 5)", b"37295"),
        (b"(M (/ 9 2) (% 8 3))(m (* 2 4) (+ 3 3))", b"46"),
        (b"(D m 5)(C 8 _)(C 2 _)(D M 4)(C 1 _)(C 9 _)", b"552449"),
    ],
)
def test_h65_lisp_v10(v10_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = v10_artifact
    assert v10_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
