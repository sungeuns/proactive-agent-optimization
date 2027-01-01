"""Release a pending public read early if enough agents have already arrived."""

import asyncio

from tools import offerwatch_catch_pool as pool


class ReadyGroup(pool.PublicGroup):
    """For a known wave, set release_at to min(target, expected callers).

    This number never lengthens the base deadline or admits clients after
    dispatch. The time bound remains necessary for sparse and partial waves.
    """

    def __init__(self, *args, release_at, **kwargs):
        super().__init__(*args, **kwargs)
        self.release_at = pool.w.num(release_at, 1, 256)

    async def _gather(self):
        await asyncio.sleep(0)
        while self._pending:
            self._wakeup.clear()
            eligible = [row[2] for row in self._pending if not row[3].done()]
            if not eligible or len(eligible) >= self.release_at:
                return
            delay = min(eligible) - self._loop.time()
            if delay <= 0:
                return
            try:
                async with asyncio.timeout(delay):
                    await self._wakeup.wait()
            except TimeoutError:
                return
