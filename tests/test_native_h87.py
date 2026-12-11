"""Tests for H87: native fixed19 2-digit (00..80) Gaussian Integer (Z/9Z[i]) REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_gauss80 import build_lisp_gauss80, reference as gauss80_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h87_lisp_gauss80_parallel() -> None:
    artifact = build_lisp_gauss80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 24
    img_path = BUILD / "test_h87_lisp_gauss80.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # z1 = 2+3i (21), z2 = 4+5i (41):
    #   z1 + z2 = 6+8i (62), z1 - z2 = 7+7i (70), z1 * z2 = 2+4i (22)
    c1 = b"(P 02 03)(A 21 41)(S 21 41)(M 21 41)(R !! __)(I 22 __)"
    # z3 = 3+4i (31): conj(z3) = 3+5i (32), norm(z3) = 9+16 = 25, z3 * conj(z3) = (25%9)+0i = 7+0i (63)
    c2 = b"(P 03 04)(J !! __)(M 31 !!)(N 31 __)"

    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, gauss80_ref(c1)),
        (c2, gauss80_ref(c2)),
    ]
    assert gauss80_ref(c1) == b"216270220204"
    assert gauss80_ref(c2) == b"31326325"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
