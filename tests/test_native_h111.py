"""Tests for H111: O(1) Indirect RAM (81 cells 00..80 via movd + stride anchor, Zig-materialized)."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_mbir_ram import build_mbir_ram, reference as ram_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h111_mbir_indirect_ram_parallel() -> None:
    artifact_16 = build_mbir_ram(rounds=3, ram_size=16)
    artifact = build_mbir_ram(rounds=3, ram_size=81)
    # O(1) code size invariant: growing RAM from 16 to 81 cells adds 0 code cells
    assert artifact.cells["CODE_END"] == artifact_16.cells["CODE_END"]
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 16
    img_path = BUILD / "test_h111_mbir_ram.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Unwritten reads return 00; write & non-destructive double read across boundary addresses 00, 26, 27, 54, 80
        (
            b"(R 00 __)(R 80 __)(W 00 13)(W 26 42)(W 27 59)(W 54 71)(W 80 80)"
            b"(R 00 __)(R 00 __)(R 26 __)(R 27 __)(R 54 __)(R 80 __)",
            b"00001342597180131342597180",
        ),
        # RMW add with wraparound mod 81, swap (including distinct & same-address), and ANS chaining (!!)
        (
            b"(W 10 75)(A 10 10)(R 10 __)(W 20 33)(X 10 20)(R 10 __)(R 20 __)(X 10 10)(W 30 !!)(R 30 __)",
            b"75040433043304333333",
        ),
        # 4-hop pointer chain: RAM[05]=17, RAM[17]=63, RAM[63]=09, RAM[09]=77 -> P 05 = RAM[17]=63, P !! = RAM[RAM[63]]=RAM[09]=77
        (
            b"(W 05 17)(W 17 63)(W 63 09)(W 09 77)(P 05 __)(P !! __)",
            b"176309776377",
        ),
    ]
    for stdin, expected in cases:
        assert ram_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
