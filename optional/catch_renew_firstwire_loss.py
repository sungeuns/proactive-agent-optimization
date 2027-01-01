"""Replay event-correlated losses, aligned repairs and signal lag on retained aggregates."""

import argparse
import json
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_firstlook_cache as cache
from . import catch_renew_firstlook_demand as d

PLAN = d.ROOT / "research/catch-renew-firstwire-loss-plan.ko.md"
EXT = d.ROOT / "research/catch-renew-firstwire-loss-extension.ko.md"
EXT_PIN = "e7081c1f29a0ee986eb7606b033aa057a3380d1e976a3f4a2691adf8fbce2251"
CURSOR = d.ROOT / "research/catch-renew-firstwire-loss-cursor.ko.md"
CURSOR_PIN = "98f9cb57018e1acdd4b699714ed51a99272c1a8da5b0a7c379783bb30be9fe27"
OUT = d.ROOT / "results/catch-renew-firstwire-loss.json"
PLAN_PIN = "1c4227f5474e9adadf9054a568c2091399d733865b2e8e20288a0b6bd6e6aa31"
PIN = "1ab96bacfdcf4f36ccd8e506f7b989a0555b269bf790a2b79ee0d11a1258e5b1"
STEP = 300
OFFSETS = 100
LAGS = (0, 5, 30, 60, 90, 120, 150, 180, 300, 600)
CUTS = (300, 3600, 86400)
BACKUPS = (
    "alone",
    "hour",
    "day",
    "journal0",
    "journal1",
    "journal60",
    "fast1",
    "fast60",
    "race1",
    "race60",
)
original = d.tally
need = d.need


class Groups(d.Work):
    """Only retain a transient list of durations grouped by interested price change."""

    def __init__(self):
        super().__init__()
        self.events = {}
        self.current = None

    def drop(self, item, now):
        n = self.usage["broadcasts"]
        super().drop(item, now)
        if self.usage["broadcasts"] > n:
            self.events[now, item] = []

    def offer(self, item, t, start, span):
        need(self.current is None)
        self.current = (t, item, start, span)

    def count(self, row, age, short, long, reason):
        t, item, start, span = self.current
        need(age == t - start and short == span)
        self.current = None
        self.events[t, item].append((short, long))
        original(row, age, short, long, reason)


def read(folder):
    need(sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    earlier = d.frozen()
    counts = {}
    work = Groups()
    with patch.object(d, "tally", work.count):
        audit, groups = d.replay(
            d.source.timeline(folder, "cosmetics", counts), work=work
        )
    need(
        audit == earlier["audit"]
        and groups == earlier["groups"]
        and counts == earlier["rows"]
    )
    need(
        work.usage == earlier["work"]
        and len(work.events) == earlier["work"]["broadcasts"]
    )
    need(sum(bool(values) for values in work.events.values()) == audit["usedDrops"])
    return [(t, work.events[t, sku]) for t, sku in sorted(work.events)]


def change(a, b, span):
    return int(b < span <= a), int(a < span <= b)


def gap(values):
    return values[0] - values[1]


def total(seq):
    pos = neg = 0
    for good, bad in seq:
        pos += good
        neg += bad
    return pos, neg


def interrupt(ordered, width, start, end):
    """Change the lost sum at every boundary, including negative weights."""
    need(0 < width <= end - start)
    changes = defaultdict(int)
    for t, n in ordered:
        need(start <= t < end)
        changes[max(start, t - width + 1)] += n
        changes[t + 1] -= n
    changes[start] += 0
    loss = 0
    worst = None
    for t in sorted(changes):
        if t > end - width:
            break
        loss += changes[t]
        worst = loss if worst is None else max(worst, loss)
    return worst


def positions(vector, changes):
    """Apply event-specific changes to both directions of the paired table."""
    return [
        vector[0] + sum(p for p, _ in changes),
        vector[1] + sum(q for _, q in changes),
    ]


def delay(t, kind):
    if kind == "alone":
        return d.WEEK
    if kind == "hour":
        return -t % 3600
    if kind == "day":
        return -t % 86400
    need(kind in BACKUPS)
    fast = kind.startswith(("fast", "race"))
    extra = int(kind[4:] if fast else kind[7:])
    return extra + (-(t + extra)) % (150 if fast else STEP)


def scenario(events, k, kind, start, end):
    keep = []
    drop = []
    for t, group in events:
        a = -t % STEP
        fallback = delay(t, kind)
        b = min(60, fallback) if kind in ("hour", "day", "race1", "race60") else 60
        when_ok = total(change(a, b, row[k]) for row in group)
        when_lost = total(change(a, fallback, row[k]) for row in group)
        keep.append(when_ok)
        drop.append((when_lost[0] - when_ok[0], when_lost[1] - when_ok[1]))
    intact = total(keep)
    offsets = [positions(intact, drop[i::OFFSETS]) for i in range(OFFSETS)]
    margins = [gap(row) for row in offsets]
    damage = [(t, -gap(row)) for (t, _), row in zip(events, drop, strict=True)]
    count = None
    rest = gap(intact)
    for i, n in enumerate(sorted((n for _, n in damage), reverse=True), 1):
        rest -= n
        if rest < 0:
            count = i
            break
    return {
        "ok": list(intact),
        "none": positions(intact, drop),
        "oneIn100": {
            "worst": offsets[margins.index(min(margins))],
            "best": offsets[margins.index(max(margins))],
            "sum": list(total(offsets)),
            "below": sum(n < 0 for n in margins),
            "equal": margins.count(0),
        },
        "maxOne": max(loss for _, loss in damage),
        "firstBelow": count,
        "minGap": gap(intact) - sum(max(0, m) for _, m in damage),
        "windowLoss": {str(w): interrupt(damage, w, start, end) for w in CUTS},
    }


def cursor(events, k):
    result = {}
    for step in (60, 150, 300):
        for wait in (0, 1, 60):
            for read in (0, 1, 5, 60):
                instant = [0, 0]
                both = [0, 0]
                for t, group in events:
                    a = -t % STEP
                    b = wait + (-(t + wait)) % step + read
                    for row in group:
                        span = row[k]
                        instant[0] += b < span <= a
                        instant[1] += a < span <= b
                        both[0] += b < span <= a + read
                        both[1] += a + read < span <= b
                result[f"{step}/{wait}/{read}"] = [instant, both]
    return result


def derive(trace):
    """Compare the same grouped loss calculation using a de-identified local trace."""
    groups = {}
    with trace.open("rb") as f:
        for line in f:
            t, kind, i, short, long = line.split()
            if kind == b"D" and int(long) > 0:
                groups[int(t), i] = []
            if kind == b"W":
                groups[int(t), i].append((int(short), int(long)))
    return report([(t + d.WEEK, spans) for (t, _), spans in groups.items()])


def report(events):
    result = {
        "extension": EXT_PIN,
        "cursorPlan": CURSOR_PIN,
        "source": d.PIN,
        "checks": cache.PIN,
        "plan": PLAN_PIN,
        "messages": len(events),
    }
    for k, label in enumerate(("Short", "Long")):
        spans = [(-t % STEP, row[k]) for t, items in events for row in items]
        base = sum(a < span for a, span in spans)
        threshold = sorted((span for _, span in spans), reverse=True)[base - 1] - 1
        paired = {
            str(lag): list(total(change(a, lag, span) for a, span in spans))
            for lag in sorted({*LAGS, threshold, threshold + 1})
        }
        result[label] = {
            "windows": len(spans),
            "check": base,
            "cursor": cursor(events, k),
            "lastDelay": threshold,
            "lag": paired,
            "backup": {
                kind: scenario(events, k, kind, d.WEEK, d.END) for kind in BACKUPS
            },
        }
    return result


def capture(folder):
    return report(read(folder))


def paired(pair, n, a):
    need(isinstance(pair, list) and len(pair) == 2)
    gain, loss = pair
    need(
        type(gain) is int
        and type(loss) is int
        and 0 <= gain <= n - a
        and 0 <= loss <= a
    )


def verify(data):
    need(data["source"] == d.PIN and data["checks"] == cache.PIN)
    for name, doc, pin in (
        ("plan", PLAN, PLAN_PIN),
        ("extension", EXT, EXT_PIN),
        ("cursorPlan", CURSOR, CURSOR_PIN),
    ):
        need(data[name] == pin)
        if doc.is_file():
            need(sha256(doc.read_bytes()).hexdigest() == pin)
    base = d.frozen()
    snapshots = cache.frozen()
    need(data["messages"] == base["work"]["broadcasts"])
    for label in ("Short", "Long"):
        score = data[label]
        n = score["windows"]
        a = score["check"]
        need(n == base["audit"]["entries"] and a == snapshots["hits"]["300" + label])
        limit = score["lastDelay"]
        need(type(limit) is int and 0 <= limit < d.WEEK)
        lags = score["lag"]
        need(set(lags) == set(map(str, (*LAGS, limit, limit + 1))))
        prev = [n, 0]
        for x in sorted(map(int, lags)):
            pair = lags[str(x)]
            paired(pair, n, a)
            need(prev[0] >= pair[0] and prev[1] <= pair[1])
            need((gap(pair) >= 0) == (x <= limit))
            prev = pair
        for x in (5, 60, 600):
            need(
                a + gap(lags[str(x)])
                == base["groups"]["all"]["signal" + str(x) + label]
            )
        table = score["cursor"]
        need(len(table) == 36)
        for period in (60, 150, 300):
            for lag in (0, 1, 60):
                prev = n
                for read in (0, 1, 5, 60):
                    instant, both = table[f"{period}/{lag}/{read}"]
                    paired(instant, n, a)
                    paired(both, n, a + gap(instant) - gap(both))
                    need(gap(instant) <= prev)
                    prev = gap(instant)
                    if read == 0:
                        need(instant == both)
                    if lag == 0:
                        need(both[1] == 0)
                    if lag == 0 and period == 300:
                        need(both == [0, 0])
        backups = score["backup"]
        for period, prefix in ((150, "fast"), (300, "journal")):
            for lag in (1, 60):
                need(
                    table[f"{period}/{lag}/0"][0] == backups[prefix + str(lag)]["none"]
                )
        need(set(backups) == set(BACKUPS))
        for kind, trial in backups.items():
            ok, none = trial["ok"], trial["none"]
            off = trial["oneIn100"]
            for pair in (ok, none, off["worst"], off["best"]):
                paired(pair, n, a)
            if kind in ("hour", "day", "race1", "race60"):
                need(ok[0] >= lags["60"][0] and ok[1] <= lags["60"][1])
            else:
                need(ok == lags["60"])
            if kind == "alone":
                need(none == [0, a])
            if kind == "journal0":
                need(none == [0, 0])
            if kind in ("hour", "day"):
                period = "3600" if kind == "hour" else "86400"
                need(a + gap(none) == snapshots["hits"][period + label])
            if kind.startswith("race"):
                need(none == backups["fast" + kind[4:]]["none"])
            need(
                off["sum"]
                == [(OFFSETS - 1) * x + y for x, y in zip(ok, none, strict=True)]
            )
            need(
                gap(off["worst"]) * OFFSETS
                <= gap(off["sum"])
                <= gap(off["best"]) * OFFSETS
            )
            need(0 <= off["below"] <= off["below"] + off["equal"] <= OFFSETS)
            need((gap(off["worst"]) < 0) == bool(off["below"]))
            need((gap(off["best"]) < 0) == (off["below"] == OFFSETS))
            need(set(trial["windowLoss"]) == set(map(str, CUTS)))
            for loss in trial["windowLoss"].values():
                need(0 <= a + gap(ok) - loss <= n)
            threshold = trial["firstBelow"]
            need(threshold is None or 1 <= threshold <= data["messages"])
            need((threshold is None) == (trial["minGap"] >= 0))
            need(-a <= trial["minGap"] <= min(gap(ok), gap(none)))
            need((threshold == 1) == (trial["maxOne"] > gap(ok)))
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, metavar="COSMETICS_FOLDER")
    parser.add_argument("--trace", type=Path, metavar="LOCAL_TSV")
    args = parser.parse_args()
    data = frozen()
    if args.raw:
        need(data == capture(args.raw))
    if args.trace:
        need(data == derive(args.trace))
    print(
        "price backup check max_delay initial_delta one_in_100_min_delta below_count worst_hour_delta"
    )
    for label in ("Short", "Long"):
        score = data[label]
        for name in BACKUPS:
            b = score["backup"][name]
            one = b["oneIn100"]
            print(
                label,
                name,
                score["check"],
                score["lastDelay"],
                gap(b["ok"]),
                gap(one["worst"]),
                one["below"],
                gap(b["ok"]) - b["windowLoss"]["3600"],
            )


if __name__ == "__main__":
    main()
