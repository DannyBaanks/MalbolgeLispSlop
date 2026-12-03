"""Tests for H89: native fixed19 2-digit (00..80) Full-Range Streaming Statistics REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_accum80 import build_lisp_accum80, reference as accum80_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h89_lisp_accum80_parallel() -> None:
    artifact = build_lisp_accum80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h89_lisp_accum80.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Full-range 00..80 stream: 40, 80, 05 -> sum=(40+80+5)%81=44, cnt=03, min=05, max=80, span=75
    c1 = b"(I 40 __)(I 80 __)(I 05 __)(S __ __)(C __ __)(N __ __)(X __ __)(D __ __)"
    # Zero boundary + reset + ANS chaining
    c2 = b"(I 70 __)(I 00 __)(N __ __)(X __ __)(D __ __)(Z __ __)(C __ __)(I 12 __)(I !! __)(S __ __)"

    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, accum80_ref(c1)),
        (c2, accum80_ref(c2)),
    ]
    assert accum80_ref(c1) == b"4080054403058075"
    assert accum80_ref(c2) == b"70000070700000121224"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
