"""Apply a deadline to each real Dunst call without changing the first experiment."""

import sys
import threading
from unittest.mock import patch

from tools.offerwatch_renew_reprice_duration import duration

from . import catch_renew_reprice_live as live

original = live.run
decode = live.link.unpack


def run(ctx, desk, pool, sku, mode, number, rep):
    local = threading.local()
    issued = [None] * len(desk)

    def receive(data, fmt):
        rows = decode(data, fmt)
        local.expiry = rows[-1][-1]
        return rows

    class Screen:
        def __init__(self, i):
            self.i = i
            self.state = desk[i].state

        def send(self, name, timeout):
            now = live.NS()
            ms = duration(local.expiry, now // live.MS)
            live.need(ms is not None and timeout == 1190 and issued[self.i] is None)
            issued[self.i] = [now, ms]
            return desk[self.i].send(name, ms)

    with patch.object(live.link, "unpack", receive):
        record = original(
            ctx, [Screen(i) for i in range(len(desk))], pool, sku, mode, number, rep
        )
    return record | {"timers": issued}


if __name__ == "__main__":
    with patch.object(live, "run", run):
        live.main(sys.argv[1])
