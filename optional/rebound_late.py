"""Late-registration price histories with shared broadcasts and local limits."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sale_times import require, unique

from . import basis_demand as h
from . import rebound_history as common
from .fold import digest

OUT = h.OUT.with_name("rebound-late.json")
PLAN = common.PLAN.with_name("rebound-late-plan.ko.md")
PIN = "356983bfae38157f94dd89f6a3fa8cc4b2ea124c7fd74e9a640c0896fcf713e9"
N = common.N
MONTHS = h.MONTHS
METHODS = ("global", "snapshot", "reset", "start", "day", "week", "all")
FIELDS = ("first", "eventual", "second", "recovered", "sent", "pulls")


def offset(item, draw, phase):
    code = h.source.source.lead.pool.assignment("rebound-late", f"{item}/{draw}")[0]
    return 4 * (code % 7) + phase


def plan(series, starts, n=N):
    """Build broadcasts before any budget is available. One SKU and one month."""
    starts = sorted(set(starts))
    ticks = {t for t, _ in series}

    def low(start, end=n):
        return {
            t
            for t, _, rank in common.rank((t, x) for t, x in series if start <= t < end)
            if rank <= 2
        }

    old = low(0)
    reset = set()
    for t, u in zip(starts, [*starts[1:], n], strict=True):
        reset.update(low(t, u))
    by_start = {s: low(s) for s in starts}
    require(reset == set.union(*by_start.values()))
    result = {name: {} for name in METHODS}
    for start in starts:
        after = {t for t in ticks if t >= start}
        result["global"][start] = 0, old & after, set()
        result["snapshot"][start] = 0, old & after, {start}
        result["reset"][start] = 0, reset & after, set()
        result["start"][start] = start, by_start[start], set()
        for key, width in (("day", 4), ("week", 28)):
            anchor = min(n, ((start + width - 1) // width) * width)
            result[key][start] = anchor, low(anchor), set(range(start, anchor))
        result["all"][start] = 0, after, set()
    return result


def blank():
    return {key: Counter(dict.fromkeys(FIELDS, 0)) for key in METHODS}


def replay(books, n=N):
    stats = Counter(pairs=0, products=0, groups=0, first=0, second=0, empty=0)
    amounts = {k: Counter(groups=0, posts=0, unique=0, readable=0) for k in METHODS}
    paid = blank()
    for series, members in books:
        schedule = plan(series, [s for s, _ in members], n)
        ticks = {t for t, _ in series}
        stats["products"] += 1
        stats["groups"] += len(schedule["start"])
        for k, cohorts in schedule.items():
            live = set()
            issued = set()
            labels = set()
            for anchor, sent, pulls in cohorts.values():
                labels.add(anchor)
                issued.update((anchor, t) for t in sent)
                live.update(pulls & ticks)
                live.update(sent)
            amounts[k].update(
                groups=len(labels),
                posts=len(issued),
                unique=len({t for _, t in issued}),
                readable=len(live),
            )
        for start, cap in members:
            due = [t for t, x in series if t >= start and x <= cap]
            stats["pairs"] += 1
            stats["first"] += int(bool(due))
            stats["second"] += int(len(due) > 1)
            stats["empty"] += int(start not in ticks)
            for k, v in schedule.items():
                _, sent, pulls = v[start]
                available = sent | pulls
                paid[k].update(
                    first=int(bool(due) and due[0] in available),
                    eventual=int(any(t in available for t in due)),
                    second=int(len(due) > 1 and due[1] in available),
                    recovered=int(any(t in available for t in due[1:])),
                    sent=len(sent),
                    pulls=len(pulls),
                )
    return {"stats": stats, "seller": amounts, "buyer": paid}


def monthly(root, month):
    _, initial, rows, slots = h.source.load(root, month)
    free = {
        item
        for item in initial
        if h.source.source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    grouped = defaultdict(list)
    for draw, phase, item, cap in rows:
        if draw < 10:
            grouped[item].append((offset(item, draw, phase), cap))
    series = {
        item: [(r[0], r[3]) for r in h.announcements(slots, item, item in free, 0, 1)]
        for item in grouped
    }
    data = {}
    for key in ("all", "late", "control"):

        def groups(key=key):
            for item, rows in grouped.items():
                if key == "late":
                    rows = [(s, v) for s, v in rows if s > 0]
                if key == "control":
                    rows = [(0, v) for _, v in rows]
                if rows:
                    yield series[item], rows

        data[key] = replay(groups())
    print(month, data["all"]["stats"], flush=True)
    return data


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            h.OUT,
            common.OUT,
            Path(h.__file__),
            Path(h.source.__file__),
            Path(common.__file__),
        )
    }


def build(root):
    return {"sources": sources(), "months": {m: monthly(root, m) for m in MONTHS}}


def summarize(data, name="all"):
    out = common.add([v[name] for v in data["months"].values()])
    _, costs = h.aggregate(h.load(), "waiver", "often")
    out["fixed"] = 3 * (out["stats"]["pairs"] + costs["full", "1", 1])
    return out


def cost(out, policy, lost=False):
    cell = out["buyer"][policy]
    return (
        out["fixed"]
        + cell["sent"]
        + cell["pulls"]
        + 3 * cell["recovered" if lost else "eventual"]
    )


def check(data):
    require(data["sources"] == sources() and tuple(data["months"]) == MONTHS)
    baseline = common.load()["months"]
    for m, months in data["months"].items():
        require(tuple(months) == ("all", "late", "control"))
        ctrl = months["control"]
        older = baseline[m]["often"]
        require(
            ctrl["stats"]["pairs"]
            == older["stats"]["pairs"]
            == months["all"]["stats"]["pairs"]
        )
        require(ctrl["stats"]["first"] == older["stats"]["hits"])
        require(
            ctrl["stats"]["second"] == older["stats"]["hits"] - older["stats"]["single"]
        )
        require(ctrl["seller"]["start"]["posts"] == older["depth"]["2"]["posts"])
        require(ctrl["buyer"]["start"]["sent"] == older["depth"]["2"]["attempts"])
        require(0 < months["late"]["stats"]["pairs"] < months["all"]["stats"]["pairs"])
        for record in months.values():
            stats = record["stats"]
            require(0 <= stats["second"] <= stats["first"] <= stats["pairs"])
            s, b = record["seller"], record["buyer"]
            require(s["reset"]["unique"] == s["reset"]["posts"] == s["start"]["unique"])
            require(b["reset"]["sent"] >= b["start"]["sent"])
            require(b["snapshot"]["pulls"] == stats["pairs"])
            for k in METHODS:
                require(0 <= b[k]["first"] <= b[k]["eventual"] <= stats["first"])
                require(0 <= b[k]["second"] <= b[k]["recovered"] <= stats["second"])
                require(b[k]["recovered"] <= b[k]["eventual"])
                require(0 <= s[k]["unique"] <= s[k]["posts"] <= b[k]["sent"])
                require(s[k]["unique"] <= s[k]["readable"] <= s["all"]["unique"])
                if k not in ("snapshot", "global"):
                    require(
                        b[k]["first"] == stats["first"]
                        and b[k]["second"] == stats["second"]
                    )


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.cosmetics:
        require(build(args.cosmetics) == data)
    for name in ("all", "late", "control"):
        result = summarize(data, name)
        print(name, result["stats"])
        for k in METHODS:
            print(
                k,
                result["seller"][k]["posts"],
                result["buyer"][k]["sent"],
                cost(result, k),
                result["buyer"][k]["first"],
                result["buyer"][k]["second"],
            )


if __name__ == "__main__":
    main()
