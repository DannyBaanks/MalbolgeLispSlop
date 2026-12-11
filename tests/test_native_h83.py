"""Tests for H83: native fixed19 4-Tap FIR / Moving-Difference & Min/Max DSP Filter VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_dsp4 import build_lisp_dsp4, reference as dsp4_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h83_lisp_dsp4_parallel() -> None:
    artifact = build_lisp_dsp4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 28
    img_path = BUILD / "test_h83_lisp_dsp4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Shift in 1, 2, 3, 2 -> boxcar sum=8, diff(2-3)=-1(47='/'), FIR=2*2+3+2=9, max=3, min=1
        (b"(i 1 _)(i 2 _)(i 3 _)(i 2 _)(s _ _)(w _ _)(m _ _)(n _ _)(g 0 _)(g 3 _)", b"1232893121"),
        # Difference + zero + ANS chaining
        (b"(i 1 _)(i 4 _)(d _ _)(i ! _)(s _ _)(z _ _)(s _ _)(m _ _)", b"14338000"),
    ]
    for stdin, expected in cases:
        assert dsp4_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
