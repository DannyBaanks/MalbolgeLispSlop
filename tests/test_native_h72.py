"""Tests for H72: native fixed19 4-bit LFSR / CRC-4 & Bitwise Logic Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

import pytest

from slopsynth.native_lisp_crc4 import build_lisp_crc4, reference as crc4_ref
from slopsynth.zig_accel import run_dual_vm_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


@pytest.fixture(scope="module")
def crc4_artifact():
    artifact = build_lisp_crc4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h72_lisp_crc4.mb"
    artifact.write_image(img_path, prefer_zig=True)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        # Seed B=0001 (1), run 5 LFSR steps + popcount + value
        (b"(s 0 1)(L _ _)(L _ _)(L _ _)(L _ _)(L _ _)(P _ _)(V _ _)", b"1111013="),
        # CRC-4 feed stream 1, 0, 1, 1 -> read all 4 bits + popcount
        (b"(C 1 _)(C 0 _)(C 1 _)(C 1 _)(g 0 _)(g 1 _)(g 2 _)(g 3 _)(P _ _)", b"101001113"),
        # Toggle, rotate, value, ANS chaining
        (b"(s 0 1)(s 2 1)(V _ _)(R _ _)(V _ _)(X 1 _)(V _ _)", b"1150:08"),
    ],
)
def test_h72_lisp_crc4(crc4_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = crc4_artifact
    assert crc4_ref(stdin) == expected
    outputs = run_dual_vm_parallel(VMS, img_path, stdin)
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
