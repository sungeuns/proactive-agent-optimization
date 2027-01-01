"""One stream of authenticated seller snapshots, for offline trials only.

The caller owns verification and supplies a single seller, SKU, region and
currency per instance. This is not a durable outbox or a display receipt.
"""


def check(valid):
    if not valid:
        raise ValueError("Invalid observation for this stream")


def record(data):
    check(type(data) is list and len(data) == 4)
    check(all(type(x) is int for x in data))
    seq, tick, total, available = data
    check(0 < seq <= 999_999_999 and 0 < tick <= 999_999_999_999_999)
    check(0 < total <= 999_999_999 and available in (0, 1))
    return tuple(data)


class Stream:
    """Deliver increasing revisions once. Stop on an observable conflict."""

    def __init__(self):
        self._head = None
        self._stopped = False

    def observe(self, *, http, at, current, prior, end):
        check(not self._stopped and type(http) is int and 100 <= http <= 599)
        if not 200 <= http < 300:
            return "rejected"
        now = record(current)
        seq, tick, _, _ = now
        check(
            type(at) is type(end) is int
            and at >= tick
            and tick < end <= 999_999_999_999_999
        )
        before = None if prior is None else record(prior)
        if before is None:
            check(seq == 1)
        else:
            check(before[0] == seq - 1 and before[1] < tick)
        item = (now, before, end)
        if self._head:
            last, previous, _ = self._head
            if seq < last[0]:
                if seq == last[0] - 1 and previous != now:
                    self._stopped = True
                    raise ValueError("Conflicting prior revision")
                return "older"
            if seq == last[0] and self._head == item:
                return "duplicate"
            if (
                seq == last[0]
                or tick <= last[1]
                or (
                    before is not None
                    and (
                        before[0] == last[0]
                        and before != last
                        or before[0] > last[0]
                        and before[1] <= last[1]
                    )
                )
            ):
                self._stopped = True
                raise ValueError("Conflicting seller snapshots")
        self._head = item
        return "expired" if at >= end else "new"
