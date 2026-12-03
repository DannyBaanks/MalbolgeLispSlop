"""Tests for H103: native fixed19 4-Slot LFU (Least Frequently Used) Cache Mini-Lisp VM."""

from __future__ import annotations

from pathlib import Path

from slopsynth.native_lisp_lfu4 import build_lisp_lfu4, reference as lfu_ref
from slopsynth.zig_accel import run_cases_parallel

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]


def test_h103_lisp_lfu4_parallel() -> None:
    artifact = build_lisp_lfu4(rounds=3)
    assert artifact.end + 1 < 3**18
    assert artifact.alloc_summary["violations"] == 0
    img_path = BUILD / "test_h103_lisp_lfu4.mb"
    artifact.write_image(img_path, prefer_zig=True)

    # Insert A->1 (f=1), B->2 (f=1), C->3 (f=1), D->4 (f=1); bump A and B so C,D have f=1 (LRU=C);
    # put E->5 evicts C (min freq=1, oldest among C,D); verify C missing, D present, A freq=2
    c1 = b"(p A 1)(p B 2)(p C 3)(p D 4)(g A _)(p B 9)(p E 5)(g C _)(g D _)(f A _)(f B _)(c _ _)"
    # Evict, frequency cap/update, ANS chaining, and clear
    c2 = b"(p X 7)(g X _)(f X _)(p Y !)(e X _)(e X _)(f X _)(g Y _)(c _ _)(x _ _)(c _ _)(g Y _)"
    cases = [
        (b"", b""),
        (b"\x00", b""),
        (c1, lfu_ref(c1)),
        (c2, lfu_ref(c2)),
    ]
    assert lfu_ref(c1) == b"123419504224"
    assert lfu_ref(c2) == b"772210021000"

    rows = run_cases_parallel(VMS, img_path, cases, max_workers=4)
    for _stdin, expected, outputs in rows:
        for out in outputs:
            assert out == expected
        if len(outputs) > 1:
            assert all(out == outputs[0] for out in outputs[1:])
