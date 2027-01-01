"""Single-loop pilot for sharing a pinned, anonymous public WooCommerce read.

The caller owns the origin transport, budgets, consent and current cart checks.
No subscriber names, SKUs, carts or prices are inputs to the shared reader.
"""

import asyncio
import contextvars
import time
from dataclasses import dataclass
from types import MappingProxyType

from tools import offerwatch_catch_notice as notice

w, need = notice.w, notice.need


@dataclass(frozen=True)
class Origin:
    store: str
    path: str
    body: bytes
    fresh: bool
    status: int


@dataclass(frozen=True)
class Receipt:
    joined_ms: int
    requested_ms: int
    observed_ms: int
    _period: object
    _items: object


def utc_ms():
    return time.time_ns() // 1_000_000


class PublicGroup:
    """One instance per merchant, approval set, public pricing context and event loop.

    fetch(path) is an async function supplied by the trusted host. A read
    made after a dispatch always queues for a NEW fetch, even in the same ms.
    """

    def __init__(
        self,
        store,
        approved,
        fetch,
        *,
        wait_ms=0,
        reserve_ms=300,
        timeout_ms=900,
        clock=utc_ms,
    ):
        self.store = w.sku(store)
        self.path = notice.path(approved)
        self.approved = MappingProxyType(approved.copy())
        self._fetch = fetch
        self._clock = clock
        self._delay = w.num(wait_ms, 0, 500) / 1000
        self._reserve = w.num(reserve_ms, 0, 1000)
        self._wakeup = asyncio.Event()
        self._timeout = w.num(timeout_ms, 1, 1000) / 1000
        self._loop = asyncio.get_running_loop()
        self._pending = []
        self._active = []
        self._worker = None
        self._period = object()
        self._closed = False

    def invalidate(self):
        """Retire outstanding and previous samples on a trusted change or scope reset."""
        need(asyncio.get_running_loop() is self._loop)
        self._period = object()
        for *_, future in self._pending + self._active:
            if not future.done():
                future.set_result(None)
        self._pending = []
        self._wakeup.set()

    async def close(self):
        self._closed = True
        self.invalidate()
        if self._worker is not None:
            task = self._worker
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def read(self, *, store, consent, before_ms=None):
        need(asyncio.get_running_loop() is self._loop)
        if (
            self._closed
            or store != self.store
            or consent is not True
            or len(self._pending) + len(self._active) >= 256
        ):
            return None
        joined = w.num(self._clock())
        deadline = joined + 1001
        if before_ms is not None:
            deadline = min(deadline, w.num(before_ms))
        if deadline <= joined:
            return None
        budget = max(0, deadline - joined - self._reserve - 1)
        dispatch = self._loop.time() + min(self._delay, budget / 1000)
        future = self._loop.create_future()
        self._pending.append((joined, deadline, dispatch, future))
        self._wakeup.set()
        if self._worker is None:
            # Never run the shared transport in the first subscriber's context.
            self._worker = self._loop.create_task(
                self._serve(), context=contextvars.Context()
            )
        return await future

    async def _gather(self):
        # Even zero delay lets tasks already runnable on this loop enrol.
        await asyncio.sleep(0)
        while self._pending:
            self._wakeup.clear()
            delay = min(row[2] for row in self._pending) - self._loop.time()
            if delay <= 0:
                return
            try:
                async with asyncio.timeout(delay):
                    await self._wakeup.wait()
            except TimeoutError:
                return

    async def _serve(self):
        try:
            while self._pending:
                await self._gather()
                # Seal the cohort before invoking the transport. No await in between.
                self._active, self._pending = self._pending, []
                started = w.num(self._clock())
                for joined, deadline, _, fut in self._active:
                    if not fut.done() and not joined <= started < deadline:
                        fut.set_result(None)
                if not any(not fut.done() for *_, fut in self._active):
                    self._active = []
                    continue
                period = self._period
                packet = None
                try:
                    async with asyncio.timeout(self._timeout):
                        origin = await self._fetch(self.path)
                    seen = w.num(self._clock())
                    need(
                        isinstance(origin, Origin)
                        and origin.store == self.store
                        and origin.path == self.path
                    )
                    need(
                        type(origin.status) is int
                        and origin.status == 200
                        and origin.fresh is True
                    )
                    need(started <= seen <= started + 1000 and period is self._period)
                    items = notice.snapshot(dict(self.approved), origin.body)
                    packet = MappingProxyType(
                        {s: MappingProxyType(v) for s, v in items.items()}
                    )
                except Exception:  # noqa: BLE001 - host transports have arbitrary error types
                    # Do not echo response text, subscriber data or exception details.
                    packet = None
                for joined, deadline, _, future in self._active:
                    if not future.done():
                        valid = (
                            packet is not None and joined <= started <= seen < deadline
                        )
                        future.set_result(
                            Receipt(joined, started, seen, period, packet)
                            if valid
                            else None
                        )
                self._active = []
        finally:
            for *_, future in self._pending + self._active:
                if not future.done():
                    future.set_result(None)
            self._active = []
            self._pending = []
            self._worker = None

    def current(self, receipt):
        return (
            not self._closed
            and isinstance(receipt, Receipt)
            and receipt._period is self._period
        )


def compare(
    group, receipt, *, store, product_id, consent, bill, verified, guard, now_ms
):
    """Local check after reading consent and the one agent's guard again. No display authority."""
    hold = {"status": "hold"}
    try:
        if consent is not True or store != group.store or not group.current(receipt):
            return hold
        sku = w.sku(bill["sku"])
        need(group.approved[sku] == w.num(product_id, 1, 2**53 - 1))
        need(guard["status"] == "current" and verified["status"] == "verified")
        if (
            not w.num(bill["checked_ms"])
            <= receipt.joined_ms
            <= receipt.requested_ms
            <= receipt.observed_ms
            <= w.num(now_ms)
        ):
            return {"status": "stale"}
        if sku not in receipt._items:
            return {"status": "unavailable"}
        return notice.batch.compare(
            receipt._items[sku],
            bill,
            verified,
            guard,
            observed_ms=receipt.observed_ms,
            now_ms=now_ms,
        )
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return hold


async def check(group, *, store, product_id, consent, bill, verified, guard):
    """One private caller. Consent and guard are local zero-argument callbacks.

    The host must provide its own immutable quote and trusted coverage of
    this public group, and recheck authorization again at display time.
    """
    hold = {"status": "hold"}
    try:
        if consent() is not True or store != group.store:
            return hold
        sku = w.sku(bill["sku"])
        need(group.approved[sku] == w.num(product_id, 1, 2**53 - 1))
        first = guard()
        need(
            first["status"] == "current"
            and verified["status"] == "verified"
            and verified["sku"] == sku
        )
        checked = w.num(bill["checked_ms"])
        need(checked <= w.num(group._clock()))
        limits = [w.num(first["until_ms"]), w.num(verified["until_ms"])]
        if verified["announced_end_ms"] is not None:
            limits.append(w.num(verified["announced_end_ms"]))
        until = min(checked + 1001, min(limits) - notice.batch.DISPLAY_MS)
        if until <= group._clock():
            return {
                "status": "stale" if checked + 1000 < group._clock() else "too_late"
            }
        packet = await group.read(store=store, consent=True, before_ms=until)
        if packet is None or consent() is not True:
            return hold
        current = guard()
        need(current["status"] == "current")
        current = current | {
            "until_ms": min(w.num(current["until_ms"]), w.num(first["until_ms"]))
        }
        return compare(
            group,
            packet,
            store=store,
            product_id=product_id,
            consent=True,
            bill=bill,
            verified=verified,
            guard=current,
            now_ms=group._clock(),
        )
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return hold
