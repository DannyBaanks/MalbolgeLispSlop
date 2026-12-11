"""Tests for H108: native fixed19 4-Slot Prefix-Sum & Range Array Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_prefix4 import build_lisp_prefix4, reference as prefix_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h108_lisp_prefix4_parallel() -> None:
    artifact = build_lisp_prefix4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h108_lisp_prefix4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    c1 = b"(S 00 12)(S 01 05)(S 02 29)(S 03 18)(P 00 __)(P 02 __)(P 03 __)(R 01 03)(m 01 03)(M 00 02)"
    c2 = b"(S 01 25)(A 01 15)(S 02 !!)(G 02 __)(R 02 01)(m 03 00)(S 04 99)(P 03 __)(X __ __)(P 03 __)"
    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, prefix_ref(c1)),
        (c2, prefix_ref(c2)),
    ]
    assert prefix_ref(c1) == b"12052918124664520529"
    assert prefix_ref(c2) == b"25404040000000800000"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
