"""Tests for H109: native fixed19 2-digit (00..63) CRC-6 & 6-Bit LFSR Digest REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_crc6 import build_lisp_crc6, reference as crc6_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h109_lisp_crc6_parallel() -> None:
    artifact = build_lisp_crc6(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h109_lisp_crc6.mb"
    artifact.write_image(img_path, prefer_zig=True)

    c1 = b"(S 01 __)(L __ __)(L __ __)(L __ __)(R __ __)(P __ __)(X 42 __)(G __ __)"
    c2 = b"(S 00 __)(C 21 __)(C !! __)(B 01 __)(B 00 __)(P __ __)(S 63 __)(C 17 __)"
    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, crc6_ref(c1)),
        (c2, crc6_ref(c2)),
    ]
    assert crc6_ref(c1) == b"0103071530045252"
    assert crc6_ref(c2) == b"0063000306026349"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
