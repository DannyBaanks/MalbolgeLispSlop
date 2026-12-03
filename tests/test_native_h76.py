"""Tests for H76: Zig 0.16 zero-division bolge19 fast-path & parallel multi-case runner."""

from __future__ import annotations

import subprocess
from pathlib import Path

from slopsynth.native_lisp_crc4 import build_lisp_crc4, reference as crc4_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
BOLGE19 = BUILD / "bolge19"
VMS = [vm for vm in (BOLGE19, BUILD / "fast20") if vm.exists()]


def test_h76_bolge19_fastpath_parallel_parity() -> None:
    artifact = build_lisp_crc4(rounds=3)
    img_path = BUILD / "test_h76_parity.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        (b"(s 0 1)(L _ _)(L _ _)(P _ _)(V _ _)", crc4_ref(b"(s 0 1)(L _ _)(L _ _)(P _ _)(V _ _)")),
        (b"(C 1 _)(C 0 _)(C 1 _)(g 0 _)(P _ _)", crc4_ref(b"(C 1 _)(C 0 _)(C 1 _)(g 0 _)(P _ _)")),
    ]
    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    assert len(rows) == len(cases)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])


def test_h76_bolge19_max_steps_honored() -> None:
    img_path = BUILD / "test_h76_parity.mb"
    assert img_path.exists()
    proc = subprocess.run(
        [str(BOLGE19), str(img_path), "--max-steps", "12345"],
        input=b"(X 5 3)",
        capture_output=True,
        timeout=30,
    )
    assert proc.returncode == 0
    assert b"MAX_STEPS 12345" in proc.stderr


def test_h76_bolge19_canonical_loader_rejects_invalid(tmp_path: Path) -> None:
    bad_img = tmp_path / "bad.mb"
    bad_img.write_bytes(b"!!!")
    proc = subprocess.run(
        [str(BOLGE19), str(bad_img), "--loader", "canonical"],
        input=b"",
        capture_output=True,
        timeout=30,
    )
    assert proc.returncode == 2
