"""Tests for H63: native fixed19 2-digit (00..80) Euclidean GCD / min / max / abs-diff REPL."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_gcd80 import build_lisp_gcd80, reference as gcd80_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def gcd80_artifact():
    artifact = build_lisp_gcd80(rounds=3)
    assert max(artifact.image) < 128
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h63_lisp_gcd80.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        (b"(g 48 18)(g 80 35)(g 55 34)(g 00 42)(g 42 00)", b"0605014242"),
        (b"(m 73 19)(M 73 19)(d 19 73)(d 73 19)", b"19735454"),
        (b"(g 72 48)(+ !! 12)(g !! 60)(d !! 05)", b"24361207"),
    ],
)
def test_h63_lisp_gcd80(gcd80_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = gcd80_artifact
    assert gcd80_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
