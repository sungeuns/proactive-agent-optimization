"""Bound the final group by the number of participants left in a known round."""

import asyncio

from tools.offerwatch_catch_pool_wave import ReadyGroup, pool


class RoundGroup(ReadyGroup):
    """Use once per fixed wave, with one read or skip per admitted participant."""

    def __init__(self, *args, expected, release_at, **kwargs):
        super().__init__(*args, release_at=release_at, **kwargs)
        self._left = self._open = pool.w.num(expected, 1, 256)
        self.release_at = min(self.release_at, self._left)

    def _complete(self):
        self._left -= 1
        self.release_at = min(self.release_at, max(1, self._left))
        self._wakeup.set()

    def skip(self):
        """For an expected participant cancelled before entering read()."""
        pool.need(asyncio.get_running_loop() is self._loop and self._open > 0)
        self._open -= 1
        self._complete()

    async def read(self, *, store, consent, before_ms=None):
        pool.need(asyncio.get_running_loop() is self._loop)
        if (
            self._closed
            or store != self.store
            or self._open <= 0
            or consent is not True
        ):
            return None
        self._open -= 1
        try:
            return await super().read(store=store, consent=consent, before_ms=before_ms)
        finally:
            self._complete()
