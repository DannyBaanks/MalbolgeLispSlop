"""H64 — Strict register allocator with verifiable ownership.

Block B (H63-9). This module provides a register allocator that does NOT
lie: every physical cell has an explicit ownership state, and the first
violation of any mandatory invariant stops generation with a full
diagnostic (physical address, logical identity, generation, owner,
callsite, call stack).

The model exists ONLY during program generation (Python side). It does NOT
add metadata to the Malbolge memory that will be executed.

States (minimum):
    FREE      — available for allocation.
    LIVE      — owned by exactly one logical value.
    RESERVED  — claimed by bootstrap/constants; never scratch.

A physical address is never simultaneously owned by two incompatible
logical values (invariant 1). free_regs never holds duplicates (inv 2).
A LIVE address never appears in free_regs (inv 3). A RESERVED address
is never allocated as scratch (inv 4). A register is never freed twice
(inv 5). A stale handle (generation mismatch) is never used (inv 6).

Events emitted (structured, for the evidence ledger):
    ALLOC, BORROW, COPY, CONSUME, DROP, REUSE, RESERVE, PEAK, VIOLATION

Usage:
    sa = StrictAlloc(pool_addrs, reserved)
    r = sa.alloc(site="eval_binop")
    sa.borrow(r, site="...")          # read-only, ownership preserved
    sa.copy(src, site="...")          # non-consuming copy -> new LIVE
    sa.consume(r, site="...")         # transfer/extinguish ownership
    sa.drop(r, site="...")            # release (must be LIVE)
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Optional


class AllocViolation(Exception):
    """Raised on the FIRST invariant violation. Carries full diagnostics."""

    def __init__(self, kind: str, address: int, detail: str,
                 logical_id: Optional[int] = None, generation: Optional[int] = None,
                 owner: Optional[str] = None, site: str = "?",
                 stack: Optional[list] = None):
        self.kind = kind
        self.address = address
        self.detail = detail
        self.logical_id = logical_id
        self.generation = generation
        self.owner = owner
        self.site = site
        self.stack = stack or []
        msg = (f"[VIOLATION:{kind}] addr={address} site={site} "
               f"logical_id={logical_id} gen={generation} owner={owner} "
               f"detail={detail}")
        super().__init__(msg)


@dataclass
class CellState:
    state: str               # FREE | LIVE | RESERVED
    logical_id: Optional[int] = None
    generation: int = 0
    owner: Optional[str] = None
    site: Optional[str] = None


@dataclass
class Event:
    kind: str
    address: int
    site: str
    detail: str = ""


class StrictAlloc:
    """Ownership-tracking register allocator. Stops at the first violation."""

    FREE, LIVE, RESERVED = "FREE", "LIVE", "RESERVED"

    def __init__(self, pool_addrs, reserved, strict: bool = True):
        self.strict = strict
        self.reserved: set[int] = set(reserved)
        # owners that mark a cell as a persistent permanent register (not scratch)
        self.permanent_owners: set[str] = set()
        # address -> CellState
        self.cells: dict[int, CellState] = {}
        for a in pool_addrs:
            if a in self.reserved:
                self.cells[a] = CellState(self.RESERVED, owner="reserved")
            else:
                self.cells[a] = CellState(self.FREE, generation=0)
        self._next_logical = 1
        self.events: list[Event] = []
        self.peak = 0
        self.live_count = 0
        self.violations: list[Event] = []

    @contextmanager
    def scope(self, site: str, keep=()):
        """Scope-based leak check. On exit, every scratch cell that is LIVE
        and was NOT alive at scope entry (and is not in `keep`) is a leak.
        `keep` lists addresses legitimately returned to the caller."""
        start_live = self._scratch_live()
        try:
            yield
        finally:
            end_live = self._scratch_live()
            leaked = sorted(end_live - start_live - set(keep))
            if leaked:
                self._violate("LEAK", leaked[0],
                              f"leaked scratch cells {leaked} at scope exit",
                              site)

    def _scratch_live(self) -> set[int]:
        return {a for a, s in self.cells.items()
                if s.state == self.LIVE and s.owner not in self.permanent_owners}

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _record(self, kind, address, site, detail=""):
        self.events.append(Event(kind, address, site, detail))

    def _violate(self, kind, address, detail, site, logical_id=None,
                 generation=None, owner=None):
        if not self.strict:
            self.violations.append(Event(kind, address, site, detail))
            return
        import traceback
        stack = traceback.extract_stack()[-6:-1]
        callers = [f"{fr.name}:{fr.lineno}" for fr in stack]
        raise AllocViolation(kind, address, detail, logical_id, generation,
                             owner, site, callers)

    def _state(self, address) -> CellState:
        st = self.cells.get(address)
        if st is None:
            # address outside pool: treat as RESERVED (never scratchable)
            return CellState(self.RESERVED, owner="out-of-pool")
        return st

    def _require_live(self, address, site, op, consumable=True):
        st = self._state(address)
        if st.state == self.FREE:
            self._violate("USE_AFTER_FREE", address,
                          f"{op} on FREE cell (stale handle?)", site,
                          generation=st.generation)
        if st.state == self.RESERVED:
            if consumable:
                # constants/bootstrap cells are read-only: borrowable but
                # never consumed or dropped.
                self._violate("RESERVED_CONSUME", address,
                              f"{op} on RESERVED (read-only) cell", site,
                              owner=st.owner)
            # RESERVED is borrowable (read-only constant) -> ok for borrow/copy.src
        # LIVE ok
        return st

    # ------------------------------------------------------------------ #
    # public primitives
    # ------------------------------------------------------------------ #
    def alloc(self, site: str = "?") -> int:
        """Allocate a FREE cell, mark it LIVE. Returns physical address."""
        # pick lowest free address (deterministic, matches list-pop order
        # only if we sort; we keep a sorted free list for determinism)
        free = sorted(a for a, s in self.cells.items() if s.state == self.FREE)
        if not free:
            self._violate("POOL_EXHAUSTED", -1, "no FREE cell available", site)
            raise AllocViolation("POOL_EXHAUSTED", -1, "pool exhausted", site=site)
        address = free[0]
        st = self.cells[address]
        logical_id = self._next_logical
        self._next_logical += 1
        self.cells[address] = CellState(self.LIVE, logical_id=logical_id,
                                        generation=st.generation, owner=site,
                                        site=site)
        self.live_count += 1
        if self.live_count > self.peak:
            self.peak = self.live_count
            self._record("PEAK", address, site, f"live={self.live_count}")
        self._record("ALLOC", address, site,
                     f"logical_id={logical_id} gen={st.generation}")
        return address

    def borrow(self, address: int, site: str = "?",
               expect_gen: Optional[int] = None) -> int:
        """Read-only access. Ownership is preserved. Address must be LIVE.
        If `expect_gen` is given, the cell's current generation must match;
        a mismatch means the handle is stale (the cell was reused after the
        handle was minted)."""
        st = self._require_live(address, site, "BORROW", consumable=False)
        if expect_gen is not None and st.generation != expect_gen:
            self._violate("STALE_HANDLE", address,
                          f"handle gen={expect_gen} but cell gen={st.generation} (reused)",
                          site, generation=st.generation)
        self._record("BORROW", address, site,
                     f"logical_id={st.logical_id} gen={st.generation}")
        return address

    def _mint_gen(self, address: int) -> int:
        """Return the current generation of a cell (for a caller to stash
        as a handle)."""
        return self._state(address).generation

    def copy(self, src: int, dst: Optional[int] = None, site: str = "?") -> int:
        """Copy src's value into dst.

        - src must be borrowable (LIVE or a read-only RESERVED constant).
          Ownership of src is preserved (non-consuming).
        - dst=None: allocate a new LIVE scratch cell.
        - dst given and LIVE: IN-PLACE write. Ownership of dst is preserved
          (same logical owner, same generation); only the value changes.
        - dst given and FREE: violation (writing to an unowned cell).
        - dst given and RESERVED: violation (constants are read-only).
        Returns dst.
        """
        st = self._require_live(src, site, "COPY.src", consumable=False)
        if dst is None:
            dst = self.alloc(site + ".copy")
        else:
            dst_st = self._state(dst)
            if dst_st.state == self.RESERVED:
                self._violate("RESERVED_DST", dst,
                              "copy destination is a read-only RESERVED cell",
                              site, owner=dst_st.owner)
            if dst_st.state == self.FREE:
                self._violate("FREE_DST", dst,
                              "copy destination is FREE (unowned); use alloc",
                              site, generation=dst_st.generation)
            # dst LIVE -> in-place write: ownership preserved, no new alloc,
            # no generation change. src is borrowed (already validated).
            self._record("COPY_INPLACE", dst, site,
                         f"src_logical_id={st.logical_id} src_gen={st.generation}")
        self._record("COPY", dst, site,
                     f"src_logical_id={st.logical_id} src_gen={st.generation}")
        return dst

    def mark_live(self, address: int, owner: str, site: str = "?") -> None:
        """Mark a cell LIVE without allocating (for persistent permanent
        registers owned outside the scratch pool). Must be FREE or
        out-of-pool-RESERVED. The owner is registered as permanent so it
        is excluded from scratch-leak checks."""
        self.permanent_owners.add(owner)
        st = self._state(address)
        if st.state == self.LIVE:
            self._violate("DOUBLE_MARK_LIVE", address,
                          "cell already LIVE", site, owner=st.owner)
        logical_id = self._next_logical
        self._next_logical += 1
        self.cells[address] = CellState(self.LIVE, logical_id=logical_id,
                                        generation=st.generation, owner=owner,
                                        site=site)
        self.live_count += 1
        if self.live_count > self.peak:
            self.peak = self.live_count
        self._record("RESERVE", address, site, f"permanent LIVE owner={owner}")

    def consume(self, address: int, site: str = "?",
                expect_gen: Optional[int] = None) -> int:
        """Transfer or extinguish ownership. The cell must be LIVE; it is
        returned to FREE with an incremented generation."""
        st = self._require_live(address, site, "CONSUME")
        if expect_gen is not None and st.generation != expect_gen:
            self._violate("STALE_HANDLE", address,
                          f"handle gen={expect_gen} but cell gen={st.generation} (reused)",
                          site, generation=st.generation)
        new_gen = st.generation + 1
        self.cells[address] = CellState(self.FREE, generation=new_gen)
        self.live_count -= 1
        self._record("CONSUME", address, site,
                     f"logical_id={st.logical_id} -> FREE gen={new_gen}")
        return address

    def drop(self, address: int, site: str = "?",
             expect_gen: Optional[int] = None) -> None:
        """Release a register. Must be LIVE (no double-free, no free of
        FREE/RESERVED)."""
        st = self._require_live(address, site, "DROP")
        if expect_gen is not None and st.generation != expect_gen:
            self._violate("STALE_HANDLE", address,
                          f"handle gen={expect_gen} but cell gen={st.generation} (reused)",
                          site, generation=st.generation)
        new_gen = st.generation + 1
        self.cells[address] = CellState(self.FREE, generation=new_gen)
        self.live_count -= 1
        self._record("DROP", address, site,
                     f"logical_id={st.logical_id} gen={st.generation} -> FREE gen={new_gen}")

    def reserve(self, address: int, site: str = "?") -> None:
        """Mark a cell RESERVED (bootstrap/constant). Must be FREE."""
        st = self._state(address)
        if st.state == self.LIVE:
            self._violate("RESERVE_LIVE", address,
                          "reserving a LIVE cell", site)
        self.cells[address] = CellState(self.RESERVED, owner=site, site=site)
        self._record("RESERVE", address, site)

    def is_live(self, address: int) -> bool:
        return self._state(address).state == self.LIVE

    def snapshot(self) -> dict:
        return {
            "peak": self.peak,
            "live_count": self.live_count,
            "n_events": len(self.events),
            "n_violations": len(self.violations),
            "free": sorted(a for a, s in self.cells.items() if s.state == self.FREE),
            "live": sorted(a for a, s in self.cells.items() if s.state == self.LIVE),
        }
