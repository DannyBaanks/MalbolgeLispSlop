"""Tests for H64: native fixed19 4-slot mutable vector & in-guest sorting network VM."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_vec4 import build_lisp_vec4, reference as vec4_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=120)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def vec4_artifact():
    artifact = build_lisp_vec4(rounds=3)
    assert max(artifact.image) < 128
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h64_lisp_vec4.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        (b"(v 0 7)(v 1 2)(v 2 9)(v 3 4)(O _ _)(g 0 _)(g 1 _)(g 2 _)(g 3 _)", b"729422479"),
        (b"(v 0 9)(v 1 5)(v 2 1)(v 3 8)(R _ _)(g 0 _)(g 1 _)(g 2 _)(g 3 _)", b"951888159"),
        (b"(v 0 1)(v 1 3)(v 2 2)(v 3 2)(S _ _)(M _ _)(m _ _)(+ ! 4)", b"13228315"),
    ],
)
def test_h64_lisp_vec4(vec4_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = vec4_artifact
    assert vec4_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
