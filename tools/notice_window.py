"""Use part of an explicitly permitted display window to wait for fee announcements."""

from tools.notice import Gate, require


class Window(Gate):
    def __init__(self, watch, display, mode="room", **times):
        require(mode in ("pace", "room"))
        super().__init__(
            watch, display, "notice" if mode == "room" else "after", **times
        )

    def ready(self, ready_at, until):
        with self.lock:
            require(not self.released)
            require(
                type(ready_at) is int
                and type(until) is int
                and 0 < until - ready_at <= 15000
            )
            wall, mono = self._now()
            if (
                not self.stopped
                and until - ready_at >= 1200
                and wall < ready_at + 600
                and not any(stage != "opening" for _, stage in self.edits.values())
            ):
                if self.stop_at is None:
                    self.stop_at = (ready_at, until, mono + until - wall)
                require(self.stop_at[:2] == (ready_at, until))
                if mono < self.stop_at[2]:
                    return None
            return super().ready(ready_at, until)
