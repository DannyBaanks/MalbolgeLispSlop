"""Tests for H96: native fixed19 4-Slot Double-Ended Queue (Deque) Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_deque4 import build_lisp_deque4, reference as dq_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h96_lisp_deque4_parallel() -> None:
    artifact = build_lisp_deque4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h96_lisp_deque4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Push-back 1,2; push-front 3,4 -> [4,3,1,2]; overflow push-front 9 ignored; peek head/tail; pop both ends
        (b"(b 1 _)(b 2 _)(f 3 _)(f 4 _)(f 9 _)(c _ _)(h _ _)(t _ _)(F _ _)(B _ _)(h _ _)(t _ _)(c _ _)",
         b"1234944242312"),
        # Pop remaining, empty pops -> '0', ANS (!) re-push, clear
        (b"(b 7 _)(f 5 _)(B _ _)(f ! _)(h _ _)(t _ _)(F _ _)(F _ _)(F _ _)(b 8 _)(x _ _)(c _ _)(t _ _)",
         b"7577757508000"),
    ]
    for stdin, expected in cases:
        assert dq_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
