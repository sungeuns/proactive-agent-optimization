"""Price-index transfer check. No live store access, item identifiers or prices in results."""

import argparse
import json
from collections import Counter

from . import catch_renew_calendar as cal
from . import catch_renew_reads as searcher
from . import catch_renew_spacing as later

PLAN = cal.PLAN.with_name("catch-renew-holdout-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-holdout.json")
PIN = "b25a560b8d08becf2f41bd422e31a831b50927d4eb8a270ea18c17e4bf0f6329"
RESULT = "c6ad2cd98ce7497a45304ca8d1a6691dff0942b1d57f2b8c681b0d2c654cfea8"
PANEL = {"summer": cal, "autumn": later}
CAPS = (4, 8, 16, 32, 64, None)
SLOTS = 4
KINDS = ("quarter", "tail", "deep")
check = cal.check


def encode(value):
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()


def windows(lab, files):
    for pair, (a, b, _) in zip(cal.PAIRS, lab.windows(files), strict=True):
        start, end = (
            cal.at(cal.STARTS[i]) if lab is cal else later.MONDAYS[i] for i in pair
        )
        times = [
            (cal.stamp(row["start"]), cal.stamp(row["end"])) for row in files[a : b + 1]
        ]
        slots = cal.model.spacing(times, end, start)["even_3"]
        check(len(slots) == 3 and 0 < slots[0] < slots[1] < slots[2] < b - a)
        yield a, b, tuple(a + i for i in reversed(slots))


def label(values, a, b):
    """Only grading can see missing observations before the most recent normal."""
    if 0 in values[a : b + 1]:
        return "unknown"
    normal = next((-v for v in reversed(values[a + 1 : b]) if v < 0), 0)
    return "hit" if normal > values[b] else "outside"


def history(panel, ordered, b, slots):
    """For the anonymous replay, retain the cumulative cost of each selected rank."""
    read_count = 0
    selected = []
    for key in ordered:
        values = panel[key]
        for i in slots:
            read_count += 1
            value = values[i]
            if value <= 0:
                if -value > values[b]:
                    selected.append((key, read_count))
                break
        if len(selected) == SLOTS:
            break
    return read_count, selected


def seller(values, a, b):
    """Maintain a latest-normal record forward. Missing data invalidate older evidence."""
    latest = 0
    for v in values[a + 1 : b]:
        if v <= 0:
            latest = -v
    return latest > values[b]


def trace(panel, order, b, slots, labels):
    cost, selected = history(panel, order, b, slots)
    if len(slots) == 3:

        def read(key, month):
            values = panel[key]
            quote = values[slots[12 - month]]
            return None if quote == 0 else (quote < 0, -quote > values[b])

        for cap in CAPS:
            allowed = cap if cap is not None else 3 * len(order)
            chosen, used = searcher.search(order, read, SLOTS, allowed)
            check(chosen == [key for key, n in selected if n <= allowed])
            check(used == min(cost, allowed))
    return [cost, [[n, labels[k]] for k, n in selected]]


def measure(panel, a, b, quarters):
    check(len(quarters) == 3 and a < quarters[2] < quarters[1] < quarters[0] < b)
    active = {k: v for k, v in panel.items() if v[a] > 0 and v[b] > 0}
    order = sorted(active, key=lambda k: (active[k][b], k))
    reverse = sorted(active, key=lambda k: (active[k][b], -k))
    labels = {k: label(values, a, b) for k, values in active.items()}
    deep = range(b - 1, a, -1)
    record = [k for k in order if seller(active[k], a, b)][:SLOTS]
    check(record == [k for k, _ in history(active, order, b, deep)[1]])
    run = {
        "price": [0, [[0, labels[k]] for k in order[:SLOTS]]],
        "seller": [0, [[0, labels[k]] for k in record]],
        "quarter": trace(active, order, b, quarters, labels),
        "reversed": trace(active, reverse, b, quarters, labels),
        "tail": trace(active, order, b, (b - 1, b - 2, b - 3), labels),
        "deep": trace(active, order, b, deep, labels),
    }
    return {
        "active": len(order),
        "eligible": sum(x == "hit" for x in labels.values()),
        "unknown": sum(x == "unknown" for x in labels.values()),
        "methods": run,
    }


def load_panel(lab):
    files = lab.metadata()
    pairs = list(windows(lab, files))
    starts = {a for a, _, _ in pairs}
    panel = {}
    audit = Counter(rows=0, invalid=0, repeated=0)
    for i, f in enumerate(files):
        rows = cal.read(f, audit, lab.DATA)
        if i in starts:
            for key, value in rows.items():
                if value > 0 and key not in panel:
                    panel[key] = [0] * i
        for k, path in panel.items():
            path.append(rows.get(k, 0))
    return panel, pairs, dict(audit)


def extract(lab):
    panel, pairs, audit = load_panel(lab)
    regions = {}
    for r, cc in enumerate(cal.MARKETS):
        paths = {k: v for k, v in panel.items() if k % 8 == r}
        regions[cc] = [measure(paths, *span) for span in pairs]
    return {"audit": audit, "regions": regions}


def replay():
    check(cal.digest(PLAN) == PIN)
    return {"plan": PIN, "panels": {name: extract(lab) for name, lab in PANEL.items()}}


def score(path, cap, ceiling):
    full, results = path
    used = full if cap is None else min(full, cap)
    cards = Counter(value for n, value in results if n <= used)
    n = cards.total()
    identical = n == len(results)
    return Counter(
        queues=1,
        reads=used,
        ceiling=ceiling,
        checked=n,
        hit=cards["hit"],
        outside=cards["outside"],
        unknown=cards["unknown"],
        missed=ceiling - cards["hit"],
        below=int(cards["hit"] < ceiling),
        short=int(n < SLOTS),
        vacant=SLOTS - n,
        identical=int(identical),
        same_nonempty=int(identical and bool(n)),
        empty=int(not results),
        truncated=int(used < full),
    )


def integer(v, lo, hi):
    check(type(v) is int and lo <= v <= hi)


def verify_queue(row, prior, width):
    check(set(row) == {"active", "eligible", "unknown", "methods"})
    for key in ("active", "unknown", "eligible"):
        integer(row[key], 0, prior["enrolled"])
    check(row["unknown"] <= prior["enrolled"] - prior["complete"])
    check(row["active"] == prior["active"] + row["unknown"])
    check(row["eligible"] == prior["eligible"])
    counts = {
        "hit": prior["eligible"],
        "unknown": row["unknown"],
        "outside": prior["active"] - prior["eligible"],
    }
    active = row["active"]
    methods = row["methods"]
    check(set(methods) == {"price", "seller", "reversed", *KINDS})
    for method, path in methods.items():
        check(type(path) is list and len(path) == 2)
        cost, results = path
        check(type(results) is list and len(results) <= min(active, SLOTS))
        observed = Counter()
        free = method in ("price", "seller")
        max_depth = 0 if free else width if method == "deep" else 3
        integer(cost, 0 if free else min(active, SLOTS), max_depth * active)
        spent = 0
        for i, (checkpoint, status) in enumerate(results, 1):
            integer(checkpoint, 0 if free else spent + 1, cost)
            check(checkpoint <= (active - len(results) + i) * max_depth)
            observed[status] += 1
            check(observed[status] <= counts.get(status, 0))
            spent = checkpoint
        if len(results) == SLOTS:
            check(cost == spent)
        elif not free:
            check(cost >= active)
    check(len(methods["price"][1]) == min(active, SLOTS))
    check(methods["seller"][1] == [[0, s] for n, s in methods["deep"][1]])
    check(all(s != "outside" for n, s in methods["deep"][1]))
    check(len(methods["deep"][1]) >= min(SLOTS, row["eligible"]))
    check(len(methods["reversed"][1]) == len(methods["quarter"][1]))


def report(doc):
    check(set(doc) == {"plan", "panels"} and doc["plan"] == cal.digest(PLAN) == PIN)
    check(doc["panels"].keys() == PANEL.keys())
    summary = {}
    for name, lab in PANEL.items():
        lab.verify()
        prior = json.loads(lab.FILE.read_bytes())
        widths = [b - a - 1 for a, b, _ in windows(lab, lab.metadata())]
        panel = doc["panels"][name]
        check(
            panel.keys() == {"audit", "regions"}
            and encode(panel["audit"]) == encode(prior["audit"])
        )
        check(panel["regions"].keys() == prior["regions"].keys())
        aggregate = {}
        for region, queues in panel["regions"].items():
            for row, control, width in zip(
                queues, prior["regions"][region], widths, strict=True
            ):
                verify_queue(row, control, width)
                ceiling = min(SLOTS, row["eligible"])
                for method, path in row["methods"].items():
                    options = CAPS if method in KINDS else (16,)
                    for cap in options:
                        key = f"{method}/{cap or 'open'}" if method in KINDS else method
                        aggregate.setdefault(key, Counter()).update(
                            score(path, cap, ceiling)
                        )
        summary[name] = dict(sorted(aggregate.items()))
    return summary


def verify():
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    out = verify()
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(out, sort_keys=True))
