"""Tests for H78: native fixed19 2-digit (00..80) 4-Trit Ternary & Meta-Malbolge Crazy REPL."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_tern80 import build_lisp_tern80, reference as tern80_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h78_lisp_tern80_parallel() -> None:
    artifact = build_lisp_tern80(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    assert artifact.alloc_summary["scratch_peak"] <= 20
    img_path = BUILD / "test_h78_lisp_tern80.mb"
    artifact.write_image(img_path, prefer_zig=True)

    cases = [
        (b"", b""),
        (b"\x00", b""),
        # Meta-Malbolge 4-trit crazy(a, b) + ternary complement + ANS chaining
        (b"(K 00 00)(K 80 00)(K 00 80)(K 40 40)(N !! __)", tern80_ref(b"(K 00 00)(K 80 00)(K 00 80)(K 40 40)(N !! __)")),
        # Tritwise add mod 3 (X), carry/consensus (C), trit-sum (S)
        (b"(X 26 26)(C 26 26)(S 80 __)(S 40 __)(S 00 __)", tern80_ref(b"(X 26 26)(C 26 26)(S 80 __)(S 40 __)(S 00 __)")),
        # 4-trit rotate-right (R) and rotate-left (L) round-trip
        (b"(R 01 __)(R !! __)(L !! __)(L !! __)(R 53 __)(L !! __)", tern80_ref(b"(R 01 __)(R !! __)(L !! __)(L !! __)(R 53 __)(L !! __)")),
    ]
    # Sanity-check exact reference values
    assert tern80_ref(b"(K 00 00)(N 00 __)(R 01 __)(L 27 __)(S 80 __)") == b"4080270108"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
