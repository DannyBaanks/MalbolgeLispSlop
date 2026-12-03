"""Tests for H74: native fixed19 4-Cell Circular Tape Machine (Brainfuck-Lisp) VM."""

from __future__ import annotations

from pathlib import Path

import pytest

from slopsynth.native_lisp_bf4 import build_lisp_bf4, reference as bf4_ref
from slopsynth.zig_accel import run_dual_vm_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


@pytest.fixture(scope="module")
def bf4_artifact():
    artifact = build_lisp_bf4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 26
    img_path = BUILD / "test_h74_lisp_bf4.mb"
    artifact.write_image(img_path, prefer_zig=True)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        # Write 3 at cell 0, move right, write 5, wrap around left twice -> cell 3, check pos, sum
        (b"(w 3 _)(> _ _)(w 5 _)(< _ _)(< _ _)(p _ _)(z 1 _)(S _ _)", b"30530319"),
        # Increment, decrement, conditional write (ignored when non-zero), swap with neighbor
        (b"(+ 4 _)(z 9 _)(> _ _)(w 2 _)(< _ _)(s _ _)(> _ _)(- 1 _)(r _ _)", b"440242433"),
        # Wrap-around right 4 times returns to cell 0 + ANS chaining (+ ! doubles cell 0)
        (b"(w 2 _)(+ ! _)(> _ _)(w 3 _)(> _ _)(> _ _)(> _ _)(p _ _)(S _ _)", b"240300407"),
    ],
)
def test_h74_lisp_bf4(bf4_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = bf4_artifact
    assert bf4_ref(stdin) == expected
    outputs = run_dual_vm_parallel(VMS, img_path, stdin)
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
