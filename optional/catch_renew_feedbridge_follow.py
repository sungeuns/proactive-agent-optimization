"""Explore returning above the cap before the next discount. No future price access."""

from . import catch_renew_feedbridge as main

DATA = main.plug.OUT.with_name("catch-renew-feedbridge-follow.json")
PLAN = {
    "direct": (0, False, False),
    "reserve": (0, True, False),
    "paired": (0, True, True),
    "late": (2, False, False),
    "lateReserve": (2, True, False),
    "latePaired": (2, True, True),
}


class Follow:
    def __init__(self, plan=None, offset=0, drop=None):
        self.methods = plan or PLAN
        self.book = {name: main.bridge.Schedule("A") for name in self.methods}
        self.low = dict.fromkeys(self.book, False)
        self.rev = dict.fromkeys(self.book, 0)
        self.next = dict.fromkeys(self.book, None)
        self.spent = dict.fromkeys(self.book, 0)
        self.cost = {name: [0, 0] for name in self.book}
        self.offset = offset
        self.drop = drop
        self.active = {}
        self.queue = {}

    def select(self, tick, now, rows):
        first = tick < 0
        if tick != self.drop and rows:
            self.queue[tick] = [] if tick in main.HIDDEN else rows
        chosen = {}
        for name, (delay, reserve, signal) in self.methods.items():
            if (tick - self.offset) % 10 == 0:
                self.spent[name] = 0
            at = -1 if first else tick - delay
            delivery = self.queue.get(at) if first or at >= 0 else None
            if delivery:
                self.cost[name][0] += 1
            if signal and not first and delivery is not None:
                self.cost[name][1] += 1
            notice = self.book[name].apply(now, delivery or [])
            self.active[name] = bool(notice["active"])
            why = None
            if first:
                why = "registration"
            elif not reserve:
                if notice["recheck"]:
                    why = "schedule"
            elif self.low[name] and not self.active[name]:
                if (
                    self.next[name] is None
                    or tick >= self.next[name]
                    or notice["recheck"]
                ):
                    why = "rearm"
            elif not self.low[name]:
                if notice["recheck"] and self.active[name]:
                    why = "start"
                elif signal and delivery == []:
                    why = "save"
                elif self.next[name] is not None and tick >= self.next[name]:
                    why = "retry"
            if why and self.spent[name] < 2 and self.rev[name] < 31:
                chosen[name] = why
                self.rev[name] += 1
                if not first:
                    self.spent[name] += 1
        return chosen

    def observe(self, tick, chosen, amount):
        for name, why in chosen.items():
            self.low[name] = amount <= main.screen.CAP
            self.next[name] = None
            if why == "save" or (self.low[name] and not self.active[name]):
                self.next[name] = tick + 2


def inputs(data):
    return [
        (
            r["tick"],
            r["now"],
            r["rows"],
            main.codec.extract(
                r["quote"].encode(), "html" if r["tick"] % 2 else "json"
            )["quote"]["basket_minor"],
        )
        for r in data["records"]
    ]


def offline(stream, offset=0, delay=0, drop=None, details=False):
    names = ("direct", "reserve", "paired")
    host = Follow(
        {k: (delay, k != "direct", k == "paired") for k in names}, offset, drop
    )
    previous = dict.fromkeys(names, None)
    hits = {k: set() for k in names}
    log = {k: [] for k in names}
    for t, now, rows, value in stream:
        chosen = host.select(t, now, rows)
        host.observe(t, chosen, value)
        for name, reason in chosen.items():
            last = previous[name]
            entered = last is not None and last > main.screen.CAP >= value
            previous[name] = value
            if details:
                log[name].append([t, value, reason, entered])
            if entered:
                _, a, _ = main.actual(t)
                main.need(a is not None and a not in hits[name])
                hits[name].add(a)
    return log if details else {k: [len(hits[k]), host.rev[k] - 1] for k in names}


def summarize(rows):
    result = {}
    for k in rows[0]:
        hits = [r[k][0] for r in rows]
        reads = [r[k][1] for r in rows]
        signs = [r[k][0] - r["direct"][0] for r in rows]
        result[k] = {
            "hits": sum(hits),
            "min": min(hits),
            "max": max(hits),
            "reads": sum(reads),
            "wins": sum(x > 0 for x in signs),
            "ties": signs.count(0),
            "losses": sum(x < 0 for x in signs),
        }
    return {"n": len(rows), "methods": result}


def sweep(data):
    main.score(data)
    stream = inputs(data)
    result = []
    for drop in [None, *sorted(main.EDITS - main.HIDDEN)]:
        for delay in range(11):
            row = [offline(stream, i, delay, drop) for i in range(10)]
            result.append({"missing": drop, "delay": delay, "phases": row})
    return {
        "original": main.PIN,
        "withoutLoss": summarize(
            [r for v in result if v["missing"] is None for r in v["phases"]]
        ),
        "withLoss": summarize(
            [r for v in result if v["missing"] is not None for r in v["phases"]]
        ),
        "rows": result,
    }


PIN = "c454c43510d855a617874da3555fd765308f18c82bdece75b6af5c3ba6e04340"
GRID = DATA.with_name("catch-renew-feedbridge-sweep.json")
GRID_PIN = "61050e577250f86cbffb917187a53a92c4de93a6bf30603131e95484b1bf6dc9"


def frozen():
    raw = DATA.read_bytes()
    main.need(main.plug.sha(raw) == PIN)
    return main.json.loads(raw)


def verify():
    result = main.score(frozen(), Follow())
    raw = GRID.read_bytes()
    main.need(
        main.plug.sha(raw) == GRID_PIN and main.json.loads(raw) == sweep(main.frozen())
    )
    return result


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["--live"]:
        print(main.json.dumps(main.score(main.capture(Follow()), Follow())))
    else:
        main.need(not sys.argv[1:])
        print(main.json.dumps(verify()))
