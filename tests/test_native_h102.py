"""Tests for H102: native fixed19 2-digit (00..63) 6-Bit Morton Z-Order Curve, Barrel Rotate & Walsh Parity REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_morton64 import build_lisp_morton64, reference as morton_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h102_lisp_morton64_parallel() -> None:
    artifact = build_lisp_morton64(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h102_lisp_morton64.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Z(5,3)=27 (x=5=101, y=3=011 -> 0b011011 = 27), X(27)=5, Y(27)=3,
    # Z(7,7)=63, C(63,0)=6, C(45,27)=5 (45^27=54=0b110110 -> 4? wait: 45=101101, 27=011011, xor=110110 -> pop=4)
    c1 = b"(Z 05 03)(X !! __)(Z 05 03)(Y !! __)(Z 07 07)(C !! 00)(C 45 27)"
    # Rotate-left 6-bit: R(21, 01)=42, R(35, 14)=rotl(35,2)=14 (35=100011 -> 001110=14), W(27,21)=pop(011011&010101)=pop(010001)=0
    # W(63, 07)=pop(000111)&1=1
    c2 = b"(R 21 01)(R !! 06)(R 35 14)(W 27 21)(W 63 07)(Z 00 00)(X !! __)"
    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, morton_ref(c1)),
        (c2, morton_ref(c2)),
    ]
    assert morton_ref(c1) == b"27052703630604"
    assert morton_ref(c2) == b"42421400010000"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
