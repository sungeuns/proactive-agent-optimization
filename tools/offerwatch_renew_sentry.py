"""Local display control for the Runner study. Hosts authenticate all input sources."""

from tools import offerwatch_renew_show as show

w = show.watch
p, need = w.p, w.need


def public(scope, row):
    p.scope(scope)
    p.validate([row])
    return {"scope": scope.copy(), "price": row.copy()}


class Sentry:
    """One preverified unit on a trusted local event loop. Stop is terminal."""

    def __init__(self, scope, row, now):
        self.original = public(scope, row)
        w.fresh(row, now)
        need(row[4])
        self.current = row.copy()
        self.expires = min(row[5], row[1] + w.postage.AGE + 1)
        self.stopped = None
        self.at = now

    def stop(self, reason):
        if self.stopped is None:
            self.stopped = reason
        return False

    def live(self, now):
        if self.stopped:
            return False
        if not p.number(now, self.expires, self.at):
            return self.stop("time")
        self.at = now
        return True

    def change(self, packet, now, *, latest=False, all_regions=False):
        """An earlier event may be in flight. An authoritative read cannot go back."""
        if not self.live(now):
            return False
        try:
            need(type(packet) is dict and set(packet) == {"scope", "price"})
            key, row = packet["scope"], packet["price"]
            p.scope(key)
            p.validate([row])
            need(key == self.original["scope"])
            prev = self.current
            if row[0] < prev[0]:
                need(not latest and row[1] < prev[1])
                return True
            if row[0] == prev[0]:
                need(row == prev)
                return True
            need(row[0] - prev[0] <= row[1] - prev[1])
            need(row[1] <= now < row[5])
            self.current = row.copy()
            self.expires = min(self.expires, row[5])
            if all_regions or row[2:5] != self.original["price"][2:5]:
                return self.stop("revision" if all_regions else "terms")
            return True
        except (ValueError, TypeError, KeyError, IndexError):
            return self.stop("unknown")

    def cart(self, amounts, now):
        if not self.live(now):
            return False
        unit, fee = self.original["price"][2:4]
        if (
            type(amounts) is list
            and all(type(n) is int for n in amounts)
            and amounts == [201, unit, fee, unit + fee]
        ):
            return True
        return self.stop("cart")


def discard(path, handle):
    """Retire the exact display grant without confirming, consuming or unsubscribing."""
    with w.local(path) as d:
        slot = d.get("display")
        if not (
            d["active"]
            and d["ready"]
            and slot
            and slot["current"]
            and show.same(slot["current"], handle)
            and slot["binding"] == show.identity(d)
        ):
            return False
        d["pending"] = None
        d["ready"] = None
        d.pop("display")
        return True
