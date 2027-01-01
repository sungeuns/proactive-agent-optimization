"""Budget-independent peak history. Run with --replay to repeat the daily panel."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date
from itertools import groupby, product
from pathlib import Path
from typing import NamedTuple

from . import patrol_history as patrol

OUT = patrol.OUT.with_name("lantern-peak-limits.json")
PLAN = patrol.PLAN.with_name("lantern-peak-limits-plan.ko.md")
DAILY_SHA = "38aa58ae01808e6a3c1cd03429d2b408469ec59cf6e12b1a57bc2e79e7aeeb16"
PLAN_SHA = "e7042e772320ebf1597655b6df30008cfb6725bc5584695683be07af780c4102"
PIN = "8b6094760f10e83259bc24db4b22b72aaa7b8ec1f8189cfd9fcdc8e9ab6d7f98"
WIDTH = 14
STRIDES = (2, 4, 7, 13)
CAPS = (1, 2, 4)
MODES = (
    "current",
    "full",
    "changes",
    "peaks",
    "rises",
    *(f"{k}{n}" for k in ("changes", "peaks", "rises", "rolling") for n in CAPS),
)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent peak evidence")


def wire(value):
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode()


class History(NamedTuple):
    floor: int
    records: tuple

    def after(self, cursor):
        return max((v for r, v in self.records if r > cursor), default=-1)


class RiseStack:
    """Streaming producer with current total, plateau direction, and useful peaks."""

    def __init__(self):
        self.rev = -1
        self.total = None
        self.rising = False
        self.floor = 0
        self.rows = []

    def add(self, rev, total):
        require(type(rev) is int and rev > self.rev)
        require(total is None or (type(total) is int and total >= 0))
        if total is None or rev > self.rev + 1:
            self.rows.clear()
            self.floor = rev if total is None else rev - 1
            self.total = None
        if total is not None:
            if self.total is None:
                self.rising = rev > 0
            elif self.total != total:
                if self.rising and self.total > total:
                    self.rows.append((self.rev, self.total))
                self.rising = total > self.total
            while self.rows and self.rows[-1][1] <= total:
                self.rows.pop()
        self.rev, self.total = rev, total

    def history(self):
        return History(self.floor, tuple(self.rows)) if self.total is not None else None


def encode(series):
    """Build from one complete prefix, restarting coverage after any unknown day."""
    require(series and all(v is None or (type(v) is int and v >= 0) for v in series))
    full, changes, peaks = [], [], []
    floor = 0
    eligible = set()
    for rev, amount in enumerate(series):
        if amount is None:
            full.clear()
            changes.clear()
            peaks.clear()
            floor = rev
            continue
        if full and full[-1][1] != amount:
            changes.append(full[-1])
        # Preserve a plateau's direction. After a gap, its origin is unknown.
        if not full:
            rising = rev > 0
        elif amount != full[-1][1]:
            rising = amount > full[-1][1]
        if rising:
            eligible.add(rev)
        while peaks and peaks[-1][1] <= amount:
            peaks.pop()
        full.append((rev, amount))
        peaks.append((rev, amount))
    if not full:
        return {}
    peaks.pop()  # The present is always carried separately.
    out = {
        "current": History(max(0, len(series) - 2), ()),
        "full": History(floor, tuple(full[:-1])),
    }
    rises = [row for row in peaks if row[0] in eligible]
    for name, rows in (("peaks", peaks), ("changes", changes), ("rises", rises)):
        out[name] = History(floor, tuple(rows))
        for cap in CAPS:
            first = rows[-cap - 1][0] if len(rows) > cap else floor
            out[name + str(cap)] = History(first, tuple(rows[-cap:]))
    for cap in CAPS:
        out["rolling" + str(cap)] = rolling(series, cap)
    return out


def rolling(series, cap):
    """Seller retaining only a bounded stack plus the newest total."""
    floor = 0
    stack = []
    for rev, v in enumerate(series):
        if v is None:
            stack.clear()
            floor = rev
            continue
        while stack and stack[-1][1] <= v:
            stack.pop()
        stack.append((rev, v))
        if len(stack) > cap + 1:
            floor = stack.pop(0)[0]
    return History(floor, tuple(stack[:-1]))


def decide(cursor, seen, revision, now, budget, history):
    """Trusted seller-generated history. Cursor is the last fresh observation."""
    if cursor is None or seen is None or history is None:
        return "unknown"
    require(all(type(n) is int and n >= 0 for n in (cursor, seen, revision, budget)))
    if revision <= cursor or now is None:
        return "unknown"
    require(type(now) is int and now >= 0)
    require(type(history.floor) is int and 0 <= history.floor < revision)
    last = history.floor - 1
    for r, v in history.records:
        require(type(r) is int and last < r < revision and type(v) is int and v >= 0)
        last = r
    if now > budget:
        return "outside"
    if seen > budget or history.after(cursor) > budget:
        return "enter"
    return "unknown" if cursor < history.floor else "stay"


def exhaustive():
    counts = Counter()
    for length in range(2, 8):
        for s in product((0, 2, 4), repeat=length):
            docs = encode(s)
            live = RiseStack()
            for rev, v in enumerate(s):
                live.add(rev, v)
            require(live.history() == docs["rises"])
            require(
                docs["peaks"].records
                == tuple((j, v) for j, v in enumerate(s[:-1]) if v > max(s[j + 1 :]))
            )
            for i in range(length - 1):
                for b in range(6):
                    counts["queries"] += 1
                    want = (
                        "outside"
                        if s[-1] > b
                        else ("enter" if max(s[i:-1]) > b else "stay")
                    )
                    for name, h in docs.items():
                        result = decide(i, s[i], length - 1, s[-1], b, h)
                        require(
                            result == want
                            or (
                                result == "unknown"
                                and name not in ("full", "peaks", "changes", "rises")
                            )
                        )
                        if result == "unknown":
                            counts["abstentions"] += 1
                        counts["comparisons"] += 1
    return dict(counts)


def payload(group):
    """One fresh compact seller body per mode. Treat every item as a single total."""
    revision = len(group[0]) - 1
    require(all(len(s) == revision + 1 and s[-1] is not None for s in group))
    indexed = [(f"S{n:05d}", s, encode(s)) for n, s in enumerate(group)]
    costs = {}
    for name in MODES:
        items = {
            k: s[-1] if name == "current" else [s[-1], *docs[name]]
            for k, s, docs in indexed
        }
        block = wire({"rev": revision, "items": items})
        compact = wire(
            {
                "rev": revision,
                "items": {
                    k: v[0] if type(v) is list and v[1] == 0 and not v[2] else v
                    for k, v in items.items()
                },
            }
        )
        sizes = [len(docs[name].records) for _, _, docs in indexed]
        gz = len(gzip.compress(block, compresslevel=6, mtime=0))
        costs[name] = {
            "bytes": len(block),
            "gzip": gz,
            "compact_gzip": len(gzip.compress(compact, compresslevel=6, mtime=0))
            if compact != block
            else gz,
            "rows": sum(sizes),
            "max_rows": max(sizes),
        }
    return costs


def aggregate(shops, audit):
    costs = {name: Counter() for name in MODES}
    totals = {str(step): Counter(intervals=0, budgets=0) for step in STRIDES}
    covered = {
        step: {m: Counter(budgets=0, any=0, all=0) for m in MODES} for step in totals
    }
    for group in shops.values():
        for name, sizes in payload(group).items():
            top = max(costs[name]["max_rows"], sizes.pop("max_rows"))
            costs[name].update(sizes)
            costs[name]["max_rows"] = top
        for series in group:
            docs = encode(series)
            for step in STRIDES:
                cursor = WIDTH - 1 - step
                lo = max(series[cursor], series[-1])
                hi = max(series[cursor + 1 : -1])
                if hi <= lo:
                    continue
                key = str(step)
                totals[key].update(intervals=1, budgets=hi - lo)
                for name, h in docs.items():
                    hit = max(0, h.after(cursor) - lo)
                    require(hit <= hi - lo and (hit == hi - lo or cursor < h.floor))
                    covered[key][name].update(
                        budgets=hit, any=int(hit > 0), all=int(hit == hi - lo)
                    )
    audit["seller_blocks"] = len(shops)
    audit["sellers"] = len({x[0] for x in shops})
    audit["items"] = sum(map(len, shops.values()))
    return {"audit": audit, "cost": costs, "totals": totals, "covered": covered}


def sample(stream, run):
    lo, hi = [(date.fromisoformat(x) - patrol.DAY0).days for x in patrol.WINDOWS[run]]
    shops = defaultdict(list)
    audit = Counter()
    seen = set()
    for sku, rows in groupby(stream, key=lambda r: r[1]):
        require(sku not in seen)
        seen.add(sku)
        days = patrol.parse(rows)
        for begin in range(lo, hi - WIDTH + 2, WIDTH):
            calendar = [
                days[d][1] if d in days else {} for d in range(begin, begin + WIDTH)
            ]
            for seller, first in calendar[0].items():
                if isinstance(first, str):
                    continue
                audit["starts"] += 1
                sequence = [entries.get(seller) for entries in calendar]
                if not all(isinstance(x, tuple) for x in sequence):
                    audit["gap"] += 1
                elif any(x[2:] != first[2:] for x in sequence):
                    audit["flags"] += 1
                else:
                    shops[seller, begin].append(tuple(x[0] + x[1] for x in sequence))
    return aggregate(shops, audit)


def replay(path):
    with gzip.open(path, "rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == DAILY_SHA)
    panels = {}
    with gzip.open(path, "rb") as f:
        lines = (line.rstrip(b"\n").split(b"\t") for line in f)
        for era, stream in groupby(lines, key=lambda r: r[0]):
            if era == b"#":
                continue
            year = patrol.WINDOWS[int(era)][0][:4]
            require(year not in panels)
            panels[year] = sample(stream, int(era))
    return panels


EXAMPLES = {
    "descending": ((8, 15, 12, 11, 10, 9, 8), 10),
    "rollback": ((8, 15, 9, 8, 10), 10),
    "plateau": ((8, 12, 12, 12, 8, 8), 10),
    "lost": ((8, None, 8), 10),
    "known_after_loss": ((8, None, 15, 8), 10),
    "current_above": ((8, 15, 8, 14), 10),
    "equal": ((8, 10, 8), 10),
    "shipping": ((100000, 103000, 100000, 101000, 100000), 101000),
    "five_rises": ((8, 15, 8, 14, 8, 13, 8, 12, 8, 11, 8), 14),
}


def controls():
    cases = {}
    for key, (s, b) in EXAMPLES.items():
        results = {
            mode: decide(0, s[0], len(s) - 1, s[-1], b, history)
            for mode, history in encode(s).items()
        }
        cases[key] = {"totals": s, "budget": b, "results": results}
    costs = {}
    n = 365
    for name, function in {
        "daily_decline": lambda day: n - day,
        "fee_toggles": lambda day: (day % 2) * 3000,
        "declining_peaks": lambda day: n - day if day % 2 else 0,
    }.items():
        group = [
            tuple(100000 + i * 100 + function(d) for d in range(n)) for i in range(32)
        ]
        estimates = payload(group)
        costs[name] = {
            m: estimates[m]
            for m in ("full", "current", "changes", "peaks", "rises", "rises4")
        }
    return {"cases": cases, "synthetic_32_by_365": costs}


def audit_panel(panel):
    counts = panel["audit"]
    require(counts["starts"] == counts["gap"] + counts["flags"] + counts["items"])
    n = counts["items"]
    require(n >= counts["seller_blocks"] >= counts["sellers"] > 0)
    costs = panel["cost"]
    require(set(costs) == set(MODES))
    require(costs["full"]["rows"] == n * (WIDTH - 1))
    require(
        costs["rises"]["rows"] <= costs["peaks"]["rows"] <= costs["changes"]["rows"]
    )
    for name, cost in costs.items():
        cap = int(name[-1]) if name[-1].isdigit() else WIDTH - 1
        require(
            0 <= cost["max_rows"] <= cap
            and cost["max_rows"] <= cost["rows"] <= n * cost["max_rows"]
        )
        require(min(cost["bytes"], cost["gzip"], cost["compact_gzip"]) > 0)
    require(set(panel["totals"]) == set(panel["covered"]) == set(map(str, STRIDES)))
    for step, totals in panel["totals"].items():
        results = panel["covered"][step]
        require(
            0 < totals["intervals"] <= n and totals["budgets"] >= totals["intervals"]
        )
        require(set(results) == set(MODES))
        for name, c in results.items():
            require(
                0 <= c["all"] <= c["any"] <= totals["intervals"]
                and c["any"] <= c["budgets"] <= totals["budgets"]
            )
            if name in ("full", "changes", "peaks", "rises"):
                require(
                    c["all"] == totals["intervals"]
                    and c["budgets"] == totals["budgets"]
                )
            if name == "current":
                require(c["budgets"] == 0)
        for metric in ("any", "all", "budgets"):
            for cap in CAPS:
                values = [
                    results[k + str(cap)][metric] for k in ("changes", "peaks", "rises")
                ]
                require(values == sorted(values))
                require(results["rolling" + str(cap)][metric] <= values[1])
            for mode in ("changes", "peaks", "rises", "rolling"):
                hits = [results[mode + str(k)][metric] for k in CAPS]
                require(hits == sorted(hits))


def package(panels):
    require(patrol.digest(PLAN) == PLAN_SHA)
    require(set(panels) == {"2014", "2015"})
    for panel in panels.values():
        audit_panel(panel)
    return {
        "plan_sha256": PLAN_SHA,
        "daily_sha256": DAILY_SHA,
        "panels": panels,
        "credit": {
            **patrol.CREDIT,
            "changes": "Aggregated suffix maxima, price and shipping totals, omission counts and encoded sizes. No Amazon rows or IDs.",
        },
        "exhaustive": exhaustive(),
        "controls": controls(),
    }


def verify(path=None):
    require(patrol.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    panels = replay(path) if path is not None else doc["panels"]
    require(OUT.read_bytes() == wire(package(panels)) + b"\n")
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", const=patrol.CACHE, type=Path)
    args = parser.parse_args()
    report = verify(args.replay)
    print("verified", report["exhaustive"])
    for year, panel in report["panels"].items():
        print(
            year,
            panel["audit"]["items"],
            "items",
            panel["covered"]["13"]["rises"],
            "rise coverage",
        )


if __name__ == "__main__":
    main()
