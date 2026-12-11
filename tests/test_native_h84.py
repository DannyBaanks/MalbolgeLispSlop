"""Tests for H84: native fixed19 2-digit (00..80) Base-9 Pair-Pack & 2D Coordinate REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_pack80 import build_lisp_pack80, reference as pack80_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h84_lisp_pack80_parallel() -> None:
    artifact = build_lisp_pack80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h84_lisp_pack80.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Pack (5, 7) -> 5*9+7 = 52; unpack H=05, L=07; swap (7,5) -> 68
    c1 = b"(P 05 07)(H !! __)(P 05 07)(L !! __)(P 05 07)(W !! __)"
    # 2D add mod 9: (5,7) + (6,4) = (2,2) -> 20; Manhattan |(5,7)-(2,3)| = 3+4 = 7; dot (5,7).(2,3) = 10+21 = 31
    c2 = b"(A 52 58)(D 52 21)(T 52 21)(D 08 72)(T 80 80)"

    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, pack80_ref(c1)),
        (c2, pack80_ref(c2)),
    ]
    assert pack80_ref(c1) == b"520552075268"
    assert pack80_ref(c2) == b"2007311647"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
