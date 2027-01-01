"""Experimental: let the earlier caller use one newer, independently requested public read."""

import asyncio

from tools import offerwatch_catch_pool as pool


class FollowGroup(pool.PublicGroup):
    """For a host that explicitly allows waiting once for an already queued public read.

    Never trigger a second fetch for this caller. A failed or cancelled
    handoff cannot fall back to the older price. No protection is implied
    when no subsequent demand or invalidation was observed.
    """

    async def read(self, *, store, consent, before_ms=None):
        first = await super().read(store=store, consent=consent, before_ms=before_ms)
        if first is None or not self.current(first):
            return None
        if not self._pending:
            return first
        queued = [future for *_, future in self._pending if not future.done()]
        limit = first.joined_ms + 1001
        if before_ms is not None:
            limit = min(limit, before_ms)
        now = self._clock()
        if not queued or not first.observed_ms <= now < limit:
            return None
        # Use only the next set of existing futures. No extra admission,
        # re-enrolment, client identifiers, recursive follow or cancellation transfer.
        done, _ = await asyncio.wait(queued, timeout=(limit - now) / 1000)
        when = self._clock()
        if not self.current(first) or not now <= when < limit:
            return None
        for future in done:
            if future.cancelled():
                continue
            newer = future.result()
            if (
                self.current(newer)
                and first.observed_ms <= newer.requested_ms <= newer.observed_ms <= when
            ):
                return pool.Receipt(
                    first.joined_ms,
                    newer.requested_ms,
                    newer.observed_ms,
                    newer._period,
                    newer._items,
                )
        return None
