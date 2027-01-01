"""A single-consumer example for combining pending local watches. No network or threads."""

import json

if __package__:
    from . import offerwatch_renew_firstknock as app
elif __file__.endswith("offerwatch_renew_firstknock_group.py"):
    import offerwatch_renew_firstknock as app
else:
    import Knock as app


class Pending:
    """One store per instance. Initial registration and recovery force rechecks."""

    def __init__(self, products):
        self.slots = [{} for _ in range(64)]
        self.ready = {}
        self.running = None
        self.last = None
        for product in products:
            self.add(product)

    def add(self, pid):
        app.need(app.number(pid))
        bucket = self.slots[pid % 64]
        if pid not in bucket:
            bucket[pid] = None
            self.ready[pid] = None

    def remove(self, pid):
        app.need(app.number(pid))
        self.slots[pid % 64].pop(pid, None)
        self.ready.pop(pid, None)

    def mark(self, body, *, force=False):
        """Report the count of new queue entries. Keep the first position of any pending ID."""
        initial = len(self.ready)
        try:
            app.tag(body, 1)
        except ValueError:
            body = None
        if not force and body is not None and self.last == body:
            return 0
        for k, bucket in enumerate(self.slots):
            if not bucket:
                continue
            if (
                force
                or body is None
                or self.last is None
                or app.tag(body, 64 + k) != app.tag(self.last, 64 + k)
            ):
                self.ready.update(bucket)
        self.last = body
        return len(self.ready) - initial

    def begin(self, limit=100):
        app.need(self.running is None and type(limit) is int and 1 <= limit <= 100)
        keys = []
        for pid in self.ready:
            keys.append(pid)
            if len(keys) == limit:
                break
        for pid in keys:
            del self.ready[pid]
        self.running = tuple(keys) or None
        return tuple(keys)

    def finish(self, confirmed):
        """Return only still-enabled results with no newer outstanding change."""
        app.need(self.running is not None)
        ok = set(confirmed)
        app.need(all(app.number(n) for n in ok) and ok.issubset(self.running))
        usable = []
        for pid in self.running:
            if pid not in self.slots[pid % 64]:
                continue
            if pid not in ok:
                self.ready[pid] = None
            elif pid not in self.ready:
                usable.append(pid)
        self.running = None
        return tuple(usable)


def demo():
    queue = Pending(range(1, 641))
    a = "b1 " + "0" * 512 + "\n"
    b = a[: 3 + 8 * 10] + "10abcdef" + a[3 + 8 * 11 :]
    queue.mark(a)
    while batch := queue.begin():
        queue.finish(batch)
    first = queue.mark(b)
    duplicate = queue.mark(a)
    flight = queue.begin()
    queue.mark(b)
    usable = queue.finish(flight)
    return {
        "watches": 640,
        "rechecks": first,
        "extraWhileWaiting": duplicate,
        "usableAfterNewChange": len(usable),
        "waitingAfterNewChange": len(queue.ready),
    }


if __name__ == "__main__":
    print(json.dumps(demo()))
