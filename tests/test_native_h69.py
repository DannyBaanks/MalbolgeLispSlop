"""Tests for H69: native fixed19 Programmable 1D Elementary Cellular Automaton 6-Cell Ring VM."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_ca1d import build_lisp_ca1d, reference as ca1d_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def ca1d_artifact():
    artifact = build_lisp_ca1d(rounds=3)
    assert max(artifact.image) < 128
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h69_lisp_ca1d.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        # Default Rule 110: seed single '1' at C[5] -> 000001 -> step1: 000011 (pop=2) -> step2: 000111 (pop=3)
        (b"(c 5 1)(S _ _)(g 4 _)(g 5 _)(S _ _)(g 3 _)(g 4 _)(g 5 _)", b"12113111"),
        # Reprogram to Rule 90 (XOR of left and right: 0b01011010 -> R = [0,1,0,1,1,0,1,0])
        # Seed C[2]=1 -> 001000 -> step1: 010100 (pop=2) -> step2: 100010 (pop=2)
        (
            b"(r 0 0)(r 1 1)(r 2 0)(r 3 1)(r 4 1)(r 5 0)(r 6 1)(r 7 0)"
            b"(c 2 1)(S _ _)(g 1 _)(g 2 _)(g 3 _)(S _ _)(g 0 _)(g 4 _)",
            b"0101101012101211",
        ),
        # Reprogram to Rule 30 (0b00011110 -> R = [0,1,1,1,1,0,0,0]) + invert (X) + popcount (P) + query (q)
        (
            b"(r 0 0)(r 1 1)(r 2 1)(r 3 1)(r 4 1)(r 5 0)(r 6 0)(r 7 0)"
            b"(q 4 _)(c 3 1)(S _ _)(P _ _)(X _ _)",
            b"0111100011333",
        ),
    ],
)
def test_h69_lisp_ca1d(ca1d_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = ca1d_artifact
    assert ca1d_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
