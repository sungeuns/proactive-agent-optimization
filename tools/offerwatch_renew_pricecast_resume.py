"""Local one-shot continuity across a transport interruption, never a display permit."""

import runpy
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_pricecast as cast
else:
    cast = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name("cast.py"))))

fg = cast.fg


class Resume:
    """Create once per live viewer from its latest authenticated observation.

    The owner must rotate the in-memory epoch on identity, grant or rule changes,
    discard this object on any intervening observation, and check consent, total,
    stock, time and deduplication again at the display boundary.
    """

    def __init__(self, prior, sku, cap, epoch):
        fg.require(type(prior) is fg.Quote and fg.label(sku) in prior.market.codes)
        fg.require(type(epoch) is object and fg.number(cap) <= 3000000000)
        self._saved = (prior, prior.market.codes.index(sku), cap, epoch)
        self._lock = Lock()

    def candidate(self, market, snapshot, epoch, *, now=None):
        with self._lock:
            saved, self._saved = self._saved, None
        if saved is None:
            return False
        previous, index, cap, identity = saved
        if (
            epoch is not identity
            or type(market) is not fg.Market
            or market != previous.market
        ):
            return False
        try:
            current = cast.receive(market, snapshot, now=now)
            t = fg.clock() if now is None else now
            if not (
                previous.fresh(t)
                and current.fresh(t)
                and current.revision == previous.revision + 1
                and previous.at < current.at
            ):
                return False
            a, b = previous.totals[index], current.totals[index]
            return a is not None and b is not None and a > cap >= b
        except (TypeError, ValueError, OverflowError, RecursionError):
            return False
