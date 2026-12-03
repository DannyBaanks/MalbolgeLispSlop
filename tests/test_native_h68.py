"""Tests for H68: native fixed19 2-digit (00..80) Number Theory Mini-Lisp REPL."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from slopsynth.native_lisp_numtheory80 import build_lisp_numtheory80, reference as nt_ref

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def _run_vm(vm: Path, image: Path, stdin: bytes) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=180)
    assert proc.returncode == 0, f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}"
    return proc.stdout


@pytest.fixture(scope="module")
def nt80_artifact():
    artifact = build_lisp_numtheory80(rounds=3)
    assert max(artifact.image) < 128
    assert len(artifact.image) < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 20
    img_path = BUILD / "test_h68_lisp_nt80.mb"
    img_path.write_bytes(artifact.image)
    return artifact, img_path


@pytest.mark.parametrize(
    "stdin,expected",
    [
        (b"", b""),
        (b"\x00", b""),
        # Primality across edge cases: 00, 01, 02, 03, 04, 07, 49 (7*7), 79 (prime), 80
        (b"(P 00 00)(P 01 00)(P 02 00)(P 03 00)(P 04 00)(P 07 00)(P 49 00)(P 79 00)(P 80 00)", b"000001010001000100"),
        # Integer square roots: 00, 01, 08, 09, 15, 16, 63, 64, 80
        (b"(Q 00 00)(Q 01 00)(Q 08 00)(Q 09 00)(Q 15 00)(Q 16 00)(Q 63 00)(Q 64 00)(Q 80 00)", b"000102030304070808"),
        # Divmod, div-by-0, mul mod 81, square mod 81, ANS chaining, abs-diff
        (b"(D 79 07)(R 79 07)(D 50 00)(M 07 11)(S 08 00)(Q !! 00)(d 13 77)", b"11020077640864"),
    ],
)
def test_h68_lisp_numtheory80(nt80_artifact, stdin: bytes, expected: bytes) -> None:
    _artifact, img_path = nt80_artifact
    assert nt_ref(stdin) == expected
    outputs = [_run_vm(vm, img_path, stdin) for vm in VMS]
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
