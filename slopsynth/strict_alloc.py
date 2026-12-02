"""Strict ownership-tracking register allocator for fixed19 Malbolge synthesis.

Tracks every physical register cell during Python-side program generation
(adds zero runtime overhead to emitted Malbolge images).

Invariants enforced (stops on FIRST violation when strict=True):
  1. Exclusive ownership: every pool cell is FREE, LIVE, or RESERVED.
  2. Generation-tagged handles (RegHandle): stale handles from prior
     allocations of a reused physical cell are rejected (STALE_HANDLE).
  3. No use-after-free / double-drop / double-consume (USE_AFTER_FREE).
  4. RESERVED cells are read-only: borrowable, never allocated/consumed/written.
  5. Pool exhaustion raises POOL_EXHAUSTED (never fabricates aliased slots).
  6. Scope leak detection: ``with sa.scope("fn") as sc:`` checks on exit that
     every scratch cell allocated inside the scope was either dropped or
     explicitly transferred via ``sc.keep(...)`` (LEAK).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Union


class AllocViolation(Exception):
    """Raised on the first ownership or liveness invariant violation."""

    def __init__(
        self,
        kind: str,
        address: int,
        detail: str,
        logical_id: Optional[int] = None,
        generation: Optional[int] = None,
        owner: Optional[str] = None,
        site: str = "?",
    ) -> None:
        self.kind = kind
        self.address = address
        self.detail = detail
        self.logical_id = logical_id
        self.generation = generation
        self.owner = owner
        self.site = site
        super().__init__(
            f"[VIOLATION:{kind}] addr={address} site={site} "
            f"logical_id={logical_id} gen={generation} owner={owner} detail={detail}"
        )


@dataclass(frozen=True, slots=True)
class RegHandle:
    """Generation-tagged handle to a LIVE register cell."""

    address: int
    generation: int
    logical_id: int

    def __index__(self) -> int:
        return self.address


RegRef = Union[RegHandle, int]


def reg_addr(ref: RegRef) -> int:
    return ref.address if isinstance(ref, RegHandle) else int(ref)


@dataclass
class CellState:
    state: str  # FREE | LIVE | RESERVED
    logical_id: Optional[int] = None
    generation: int = 0
    owner: Optional[str] = None
    site: Optional[str] = None


class _AllocScope:
    """Context manager for function/block-level scratch leak detection."""

    def __init__(self, alloc: "StrictAlloc", site: str, keep: Iterable[RegRef] = ()) -> None:
        self._alloc = alloc
        self._site = site
        self._kept: set[int] = {reg_addr(r) for r in keep}
        self._start_live: set[int] = set()

    def keep(self, *refs: RegRef) -> None:
        """Mark registers as legitimately returned to the enclosing scope."""
        for r in refs:
            self._kept.add(reg_addr(r))

    def __enter__(self) -> "_AllocScope":
        self._start_live = self._alloc._scratch_live()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            return
        end_live = self._alloc._scratch_live()
        leaked = sorted(end_live - self._start_live - self._kept)
        if leaked:
            self._alloc._violate(
                "LEAK",
                leaked[0],
                f"leaked scratch cells {leaked} at scope exit",
                self._site,
            )


class StrictAlloc:
    """Ownership- and generation-tracking register allocator."""

    FREE = "FREE"
    LIVE = "LIVE"
    RESERVED = "RESERVED"

    def __init__(
        self,
        pool_addrs: Iterable[int],
        reserved: Iterable[int] = (),
        strict: bool = True,
    ) -> None:
        self.strict = strict
        self.reserved: set[int] = set(reserved)
        self.permanent_owners: set[str] = set()
        self.cells: dict[int, CellState] = {}
        self._pool_order: list[int] = []
        for a in pool_addrs:
            if a in self.cells:
                continue
            self._pool_order.append(a)
            if a in self.reserved:
                self.cells[a] = CellState(self.RESERVED, owner="reserved")
            else:
                self.cells[a] = CellState(self.FREE, generation=0)
        self._next_logical = 1
        self.live_count = 0
        self.peak = 0
        self.scratch_peak = 0
        self.events_count = 0
        self.violations: list[AllocViolation] = []

    def scope(self, site: str, keep: Iterable[RegRef] = ()) -> _AllocScope:
        return _AllocScope(self, site, keep=keep)

    def _scratch_live(self) -> set[int]:
        return {
            a
            for a, s in self.cells.items()
            if s.state == self.LIVE and s.owner not in self.permanent_owners
        }

    def _violate(
        self,
        kind: str,
        address: int,
        detail: str,
        site: str,
        logical_id: Optional[int] = None,
        generation: Optional[int] = None,
        owner: Optional[str] = None,
    ) -> None:
        err = AllocViolation(kind, address, detail, logical_id, generation, owner, site)
        if not self.strict:
            self.violations.append(err)
            return
        raise err

    def _state(self, address: int) -> CellState:
        st = self.cells.get(address)
        if st is None:
            return CellState(self.RESERVED, owner="out-of-pool")
        return st

    def _check_ref(self, ref: RegRef, site: str, op: str, consumable: bool) -> tuple[int, CellState]:
        addr = reg_addr(ref)
        st = self._state(addr)
        if st.state == self.FREE:
            self._violate(
                "USE_AFTER_FREE",
                addr,
                f"{op} on FREE cell",
                site,
                generation=st.generation,
            )
        elif st.state == self.RESERVED:
            if consumable:
                self._violate(
                    "RESERVED_CONSUME",
                    addr,
                    f"{op} on RESERVED (read-only) cell",
                    site,
                    owner=st.owner,
                )
        elif isinstance(ref, RegHandle) and ref.generation != st.generation:
            self._violate(
                "STALE_HANDLE",
                addr,
                f"{op} with stale handle gen={ref.generation} (cell gen={st.generation})",
                site,
                logical_id=st.logical_id,
                generation=st.generation,
                owner=st.owner,
            )
        return addr, st

    def alloc_handle(self, site: str = "?") -> RegHandle:
        """Allocate a FREE scratch cell and return a generation-tagged RegHandle."""
        address = None
        for a in self._pool_order:
            if self.cells[a].state == self.FREE:
                address = a
                break
        if address is None:
            self._violate("POOL_EXHAUSTED", -1, "no FREE cell available", site)
            raise AllocViolation("POOL_EXHAUSTED", -1, "pool exhausted", site=site)
        st = self.cells[address]
        lid = self._next_logical
        self._next_logical += 1
        self.cells[address] = CellState(
            self.LIVE,
            logical_id=lid,
            generation=st.generation,
            owner=site,
            site=site,
        )
        self.live_count += 1
        if self.live_count > self.peak:
            self.peak = self.live_count
        sc_live = len(self._scratch_live())
        if sc_live > self.scratch_peak:
            self.scratch_peak = sc_live
        self.events_count += 1
        return RegHandle(address=address, generation=st.generation, logical_id=lid)

    def alloc(self, site: str = "?") -> int:
        """Allocate a FREE scratch cell and return its physical address."""
        return self.alloc_handle(site=site).address

    def mark_live(self, address: int, owner: str, site: str = "?") -> RegHandle:
        """Register a permanent LIVE cell (excluded from scratch-leak checks)."""
        self.permanent_owners.add(owner)
        st = self._state(address)
        if st.state == self.LIVE:
            self._violate("DOUBLE_MARK_LIVE", address, "cell already LIVE", site, owner=st.owner)
        lid = self._next_logical
        self._next_logical += 1
        self.cells[address] = CellState(
            self.LIVE,
            logical_id=lid,
            generation=st.generation,
            owner=owner,
            site=site,
        )
        self.live_count += 1
        if self.live_count > self.peak:
            self.peak = self.live_count
        self.events_count += 1
        return RegHandle(address=address, generation=st.generation, logical_id=lid)

    def borrow(self, ref: RegRef, site: str = "?") -> int:
        addr, _ = self._check_ref(ref, site, "BORROW", consumable=False)
        self.events_count += 1
        return addr

    def copy(self, src: RegRef, dst: Optional[RegRef] = None, site: str = "?") -> RegHandle:
        self._check_ref(src, site, "COPY.src", consumable=False)
        if dst is None:
            return self.alloc_handle(site=f"{site}.copy")
        dst_addr = reg_addr(dst)
        dst_st = self._state(dst_addr)
        if dst_st.state == self.RESERVED:
            self._violate("RESERVED_DST", dst_addr, "copy dst is RESERVED", site, owner=dst_st.owner)
        elif dst_st.state == self.FREE:
            self._violate("FREE_DST", dst_addr, "copy dst is FREE (unowned)", site, generation=dst_st.generation)
        elif isinstance(dst, RegHandle) and dst.generation != dst_st.generation:
            self._violate(
                "STALE_HANDLE",
                dst_addr,
                f"COPY.dst stale handle gen={dst.generation} (cell gen={dst_st.generation})",
                site,
                logical_id=dst_st.logical_id,
                generation=dst_st.generation,
                owner=dst_st.owner,
            )
        self.events_count += 1
        return RegHandle(dst_addr, dst_st.generation, dst_st.logical_id or 0)

    def consume(self, ref: RegRef, site: str = "?") -> int:
        addr, st = self._check_ref(ref, site, "CONSUME", consumable=True)
        self.cells[addr] = CellState(self.FREE, generation=st.generation + 1)
        self.live_count -= 1
        self.events_count += 1
        return addr

    def drop(self, ref: RegRef, site: str = "?") -> None:
        addr, st = self._check_ref(ref, site, "DROP", consumable=True)
        self.cells[addr] = CellState(self.FREE, generation=st.generation + 1)
        self.live_count -= 1
        self.events_count += 1

    def reserve(self, address: int, site: str = "?") -> None:
        st = self._state(address)
        if st.state == self.LIVE:
            self._violate("RESERVE_LIVE", address, "reserving a LIVE cell", site, owner=st.owner)
        self.cells[address] = CellState(self.RESERVED, owner=site, site=site)
        self.events_count += 1

    def is_live(self, ref: RegRef) -> bool:
        addr = reg_addr(ref)
        st = self._state(addr)
        if st.state != self.LIVE:
            return False
        if isinstance(ref, RegHandle):
            return ref.generation == st.generation
        return True

    def free_list(self) -> list[int]:
        return [a for a in self._pool_order if self.cells[a].state == self.FREE]

    def summary(self) -> dict[str, int]:
        return {
            "peak": self.peak,
            "scratch_peak": self.scratch_peak,
            "live": self.live_count,
            "scratch_live": len(self._scratch_live()),
            "free": len(self.free_list()),
            "events": self.events_count,
            "violations": len(self.violations),
        }
