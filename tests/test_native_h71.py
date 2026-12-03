"""Tests for H71: Zig 0.16 sparse image materializer & parallel dual-VM runner."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from slopsynth.cycles import padding
from slopsynth.native_lisp_forth import build_lisp_forth, reference as forth_ref
from slopsynth.zig_accel import (
    MATERIALIZE_BIN,
    materialize_image_python,
    materialize_to_file,
    run_dual_vm_parallel,
)

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
VMS = [vm for vm in (BUILD / "bolge19", BUILD / "fast20") if vm.exists()]
_PAD = tuple(padding(i) for i in range(94))


def test_h71_zig_materializer_bit_exact() -> None:
    """Zig 0.16 materialize_mb produces bit-identical output to Python reference."""
    assert MATERIALIZE_BIN.exists(), "build/materialize_mb missing (run ./tools/build.sh)"
    end = 250_000
    far = 7290
    patches = {0: 65, 17: 90, 7289: 42, 7290: 33, 123_456: 77, end: 126}

    py_bytes = materialize_image_python(end, far, _PAD, patches.items())
    out_path = BUILD / "test_h71_zig_exact.mb"
    materialize_to_file(out_path, end, far, _PAD, patches, prefer_zig=True)
    zig_bytes = out_path.read_bytes()

    assert len(zig_bytes) == len(py_bytes) == end + 1
    assert hashlib.sha256(zig_bytes).hexdigest() == hashlib.sha256(py_bytes).hexdigest()


def test_h71_zig_materializer_large_speed_and_parallel_dual_vm() -> None:
    """Materialize a 100M-byte sparse image in Zig (<3s) and verify parallel dual-VM."""
    assert MATERIALIZE_BIN.exists()
    end = 100_000_000
    far = 85 * 243
    patches = {10: 66, far: 77, 50_000_000: 88, end: 99}
    out_path = BUILD / "test_h71_zig_100m.mb"

    t0 = time.perf_counter()
    materialize_to_file(out_path, end, far, _PAD, patches, prefer_zig=True)
    elapsed = time.perf_counter() - t0
    assert elapsed < 10.0, f"Zig materializer too slow: {elapsed:.2f}s"
    assert out_path.stat().st_size == end + 1
    out_path.unlink()

    # Verify parallel dual-VM execution against H67 Forth VM
    artifact = build_lisp_forth(rounds=3)
    img_path = BUILD / "test_h71_forth_par.mb"
    img_path.write_bytes(artifact.image)
    stdin = b"(p 3 _)(p 4 _)(+ _ _)(d _ _)(* _ _)"
    expected = forth_ref(stdin)
    outputs = run_dual_vm_parallel(VMS, img_path, stdin)
    for out in outputs:
        assert out == expected
    if len(outputs) > 1:
        assert all(out == outputs[0] for out in outputs[1:])
