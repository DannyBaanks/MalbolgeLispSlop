"""Tests for H92: native fixed19 2-digit (00..80) Ring Z/81Z Modular Inverse & Algebra REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_ring81 import build_lisp_ring81, reference as ring_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h92_lisp_ring81_parallel() -> None:
    artifact = build_lisp_ring81(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h92_lisp_ring81.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Modular inverses: inv(2)=41, 41*2=1; inv(7)=58; inv(80)=80; non-units 0, 3, 27 -> 00
        (b"(I 02 __)(M !! 02)(I 07 __)(M !! 07)(I 80 __)(I 00 __)(I 03 __)(I 27 __)",
         b"4101580180000000"),
        # Unit test, modular division (solve 7x = 19 mod 81 -> x = 19*58 mod 81 = 49, 49*7=19), add/sub/neg
        (b"(U 01 __)(U 03 __)(U 80 __)(D 19 07)(M !! 07)(D 15 06)(A 70 25)(S 10 25)(N 17 __)",
         b"010001491900146664"),
    ]
    for stdin, expected in cases:
        assert ring_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
