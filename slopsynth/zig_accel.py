"""H71: Zig 0.16 sparse image materializer & parallel dual-VM execution helpers.

Uses ``build/materialize_mb`` (compiled from ``src/materialize_mb.zig``) to
materialize sparse fixed19 Malbolge images directly to disk without allocating
multi-hundred-megabyte Python lists or running 250M-iteration Python generators.
Falls back transparently to pure Python if ``build/materialize_mb`` is absent.
"""

from __future__ import annotations

import struct
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
MATERIALIZE_BIN = ROOT / "build" / "materialize_mb"


def pack_sparse_spec(
    end: int,
    far: int,
    pad: Sequence[int],
    patches: Iterable[tuple[int, int]],
) -> bytes:
    """Pack sparse image specification into the little-endian binary protocol."""
    if len(pad) != 94:
        raise ValueError(f"pad must have 94 bytes, got {len(pad)}")
    patch_list = list(patches)
    header = struct.pack("<II94sI", end, far, bytes(pad), len(patch_list))
    body = bytearray(len(patch_list) * 5)
    off = 0
    for addr, val in patch_list:
        struct.pack_into("<IB", body, off, addr, val)
        off += 5
    return header + bytes(body)


def materialize_image_python(
    end: int,
    far: int,
    pad: Sequence[int],
    patches: Iterable[tuple[int, int]],
) -> bytes:
    """Pure-Python reference materializer (exact oracle for materialize_mb.zig)."""
    img = bytearray(end + 1)
    if far <= end:
        pad_b = bytes(pad)
        # Tile 64 cycles at a time in Python too for fast fallback
        start_phase = far % 94
        shifted = pad_b[start_phase:] + pad_b[:start_phase]
        tile = shifted * 64
        tlen = len(tile)
        pos = far
        total = end + 1
        while pos < total:
            take = min(tlen, total - pos)
            img[pos : pos + take] = tile[:take]
            pos += take
    for addr, val in patches:
        if addr > end:
            raise ValueError(f"patch addr {addr} > end {end}")
        if val >= 128:
            raise ValueError(f"non-ASCII patch value {val} at {addr}")
        img[addr] = val
    return bytes(img)


def materialize_to_file(
    out_path: Path,
    end: int,
    far: int,
    pad: Sequence[int],
    patches: Mapping[int, int] | Iterable[tuple[int, int]],
    *,
    prefer_zig: bool = True,
) -> Path:
    """Materialize a sparse fixed19 image directly to ``out_path`` via Zig 0.16."""
    items = patches.items() if isinstance(patches, Mapping) else patches
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if prefer_zig and MATERIALIZE_BIN.exists():
        spec = pack_sparse_spec(end, far, pad, items)
        proc = subprocess.run(
            [str(MATERIALIZE_BIN), str(out_path)],
            input=spec,
            capture_output=True,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"materialize_mb failed ({proc.returncode}): {proc.stderr.decode(errors='replace')}"
            )
        return out_path
    data = materialize_image_python(end, far, pad, items)
    out_path.write_bytes(data)
    return out_path


def run_vm_once(vm: Path, image: Path, stdin: bytes, timeout: int = 180) -> bytes:
    proc = subprocess.run([str(vm), str(image)], input=stdin, capture_output=True, timeout=timeout)
    if proc.returncode != 0:
        raise AssertionError(f"{vm.name} failed ({proc.returncode}): {proc.stderr!r}")
    return proc.stdout


def run_dual_vm_parallel(
    vms: Sequence[Path],
    image: Path,
    stdin: bytes,
    timeout: int = 180,
) -> list[bytes]:
    """Run all VMs (e.g. bolge19 and fast20) concurrently and return their stdout."""
    if len(vms) <= 1:
        return [run_vm_once(vm, image, stdin, timeout=timeout) for vm in vms]
    with ThreadPoolExecutor(max_workers=len(vms)) as pool:
        futs = [pool.submit(run_vm_once, vm, image, stdin, timeout) for vm in vms]
        return [f.result() for f in futs]


def run_cases_parallel(
    vms: Sequence[Path],
    image: Path,
    cases: Sequence[tuple[bytes, bytes]],
    *,
    max_workers: int = 4,
    timeout: int = 180,
) -> list[tuple[bytes, bytes, list[bytes]]]:
    """Run multiple (stdin, expected) cases across all VMs concurrently.

    Caps concurrency at ``max_workers`` (default 4) so multi-hundred-MB images
    stay well within CI/local memory limits while running ~2-4x faster than
    sequential execution.
    """
    jobs: list[tuple[int, int, Path, bytes]] = []
    for ci, (stdin, _exp) in enumerate(cases):
        for vi, vm in enumerate(vms):
            jobs.append((ci, vi, vm, stdin))
    results: list[list[bytes]] = [[b""] * len(vms) for _ in cases]
    workers = max(1, min(max_workers, len(jobs)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        fut_map = {
            pool.submit(run_vm_once, vm, image, stdin, timeout): (ci, vi)
            for ci, vi, vm, stdin in jobs
        }
        for fut, (ci, vi) in fut_map.items():
            results[ci][vi] = fut.result()
    return [(cases[i][0], cases[i][1], results[i]) for i in range(len(cases))]
