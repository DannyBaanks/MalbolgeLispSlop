"""Tests for H67: native fixed19 4-Slot Forth Stack Machine Mini-Lisp VM."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_forth import build_lisp_forth, reference as forth_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def forth_artifact():
    artifact = build_lisp_forth(rounds=3)
    assert max(artifact.image) < 128
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 30
    img_path = BUILD / "test_h67_lisp_forth.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        # RPN: (3 + 4) * 1 = 7, check depth along the way
        (b"(n _ _)(p 3 _)(p 4 _)(n _ _)(+ _ _)(n _ _)(p 1 _)(* _ _)(k _ _)(n _ _)", b"0342711770"),
        # DUP, SWAP, OVER, -: push 2, dup -> [2,2], + -> [4], push 7, swap -> [4,7], - -> 7-4=3
        (b"(p 2 _)(d _ _)(+ _ _)(p 7 _)(w _ _)(- _ _)", b"224743"),
        # ROT: push 1, push 2, push 3 -> [3,2,1], rot -> [1,3,2], pop 3x -> 1,3,2
        (b"(p 1 _)(p 2 _)(p 3 _)(r _ _)(k _ _)(k _ _)(k _ _)", b"1231132"),
        # OVER + min/max: push 6, push 2, over -> [6,2,6], m -> [2,6], M -> [6]
        (b"(p 6 _)(p 2 _)(o _ _)(m _ _)(M _ _)", b"62626"),
        # ANS chaining: push 3, dup, *, push ! -> 9, - -> 0
        (b"(p 3 _)(d _ _)(* _ _)(p ! _)(- _ _)", b"33990"),
    ],
)
def test_h67_lisp_forth(forth_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = forth_artifact
    assert forth_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
