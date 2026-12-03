"""Tests for H81: native fixed19 4-Slot Ring-Buffer Queue (FIFO) Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_queue4 import build_lisp_queue4, reference as queue4_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h81_lisp_queue4_parallel() -> None:
    artifact = build_lisp_queue4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 28
    img_path = BUILD / "test_h81_lisp_queue4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Enqueue 1, 2, 3 -> front, count, sum, dequeue all + empty dequeue
        (b"(e 1 _)(e 2 _)(e 3 _)(f _ _)(c _ _)(S _ _)(d _ _)(d _ _)(d _ _)(d _ _)(c _ _)", b"12313612300"),
        # Ring-buffer overflow (5th enqueue overwrites oldest '1') + rotate
        (b"(e 1 _)(e 2 _)(e 3 _)(e 4 _)(e 5 _)(c _ _)(f _ _)(r _ _)(d _ _)(d _ _)", b"1234542334"),
        # Rotate partial queue, clear, ANS chaining
        (b"(e 2 _)(e 5 _)(r _ _)(e ! _)(S _ _)(x _ _)(c _ _)(S _ _)", b"2555<000"),
    ]
    for stdin, expected in cases:
        assert queue4_ref(stdin) == expected

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
