"""Pack future offers from local, pinned PromoFull editions. Dates are not wall-clock promises."""

import hashlib
import json
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from itertools import combinations
from pathlib import Path

from . import agenda_history as agenda
from . import lantern_catchup_panel as panel

ROOT = panel.archive.ROOT
PLAN = ROOT / "research/catch-window-history-plan.ko.md"
FILE = ROOT / "results/measured/catch-window-history.json"
ANCHORS = {"city_oct": "2026-10-04", "city_new": "2026-11-29", "city_dec": "2026-12-14"}
COHORTS = ("item", "restricted")
RULES = ("first", "spread", "launch", "starts", "pack", "retry", "oracle")
DAY = timedelta(days=1)


def need(ok):
    if not ok:
        raise ValueError("Inconsistent promotion window study")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sources():
    need(
        digest(PLAN)
        == "a8be509ff2ba3373b21b50d7704ff75e125d997177e58d37c588901fa1562784"
    )
    need(
        digest(panel.OUT)
        == "5abed4ab5e18d0a08738c221cde28e8415126160bb565de74541f5c91a3110db"
    )
    paths = [PLAN, panel.OUT, Path(__file__)]
    for m in (
        panel,
        panel.archive,
        agenda,
        agenda.promos,
        agenda.promos.c,
        agenda.promos.h,
    ):
        paths.append(Path(m.__file__))
    return {str(p.relative_to(ROOT)): digest(p) for p in paths}


class Units(dict):
    def add(self, row):
        k = row["chainid"], row["storeid"], row["promotionid"]
        if k in self:
            return
        try:
            prices = agenda.unit_prices(row)
        except json.JSONDecodeError:
            prices = {}
        conservative = panel.flat(row)
        self[k] = {
            sku: (p, conservative.get(sku) == {p})
            for sku, (p, src) in prices.items()
            if src == "item" and sku.strip("0")
        }


def load(name):
    meta = json.loads(panel.OUT.read_bytes())["source"][name]
    out = {}
    for rec in meta["files"]:
        v = rec["version"]
        folder = (
            "chime"
            if name == "city_oct"
            else "catchup"
            if name == "city_new"
            else "shift"
        )
        if 690 <= v <= 694:
            folder = "rollcall"
        raw = ROOT / "artifacts" / (folder + "-history") / f"citymarketshops-{v}.csv"
        rows = Units()
        day, offers, audit = panel.archive.read(raw, rows)
        need(rec == {k: audit[k] for k in rec if k != "version"} | {"version": v})
        out[day] = {
            (k, sku): (o.start, o.end, p, strict)
            for k, o in offers.items()
            for sku, (p, strict) in rows[k].items()
        }
    need([str(d) for d in sorted(out)] == [x["date"] for x in meta["days"]])
    return out


def accepted(rec, cohort):
    return cohort == "item" or rec[3]


def enroll(rates, anchor, h, cohort):
    grouped = defaultdict(list)
    for (k, sku), r in rates.items():
        if anchor < r[0] <= anchor + h * DAY and accepted(r, cohort):
            grouped[k[:2], sku].append(((k, sku), r))
    watches = {}
    excluded = 0
    for entries in grouped.values():
        if len(entries) != 1:
            excluded += 1
        else:
            watches.update(entries)
    return watches, excluded


def observe(table, d, h, cohort):
    watches, excluded = enroll(table[d], d, h, cohort)
    future = set()
    for delta in range(1, h + 1):
        t = d + DAY * delta
        for key, r in table.get(t, {}).items():
            if accepted(r, cohort) and d < r[0] <= t < r[1]:
                future.add((key, r[0], r[2]))
    same = sum(
        (key, start, price) in future for key, (start, _, price, _) in watches.items()
    )
    blocks = defaultdict(Counter)
    for key, (start, end, price, _) in watches.items():
        lo = (start - d).days
        hi = min(h, (end - d).days - 1)
        actual = 0
        for step in range(lo, hi + 1):
            t = d + step * DAY
            rec = table.get(t, {}).get(key)
            if (
                rec
                and accepted(rec, cohort)
                and rec[2] == price
                and rec[0] <= t < rec[1]
            ):
                actual |= 1 << (step - 1)
        blocks[key[0][:2]][lo, hi, actual] += 1
    bundles = sorted(
        sorted([a, b, m, n] for (a, b, m), n in rows.items())
        for rows in blocks.values()
    )
    return {
        "future": len(future),
        "same_start": same,
        "ambiguous": excluded,
        "branches": bundles,
    }


def extract():
    out = {}
    for name in ANCHORS:
        table = load(name)
        out[name] = {}
        for h in (3, 7):
            out[name][str(h)] = {
                str(d): {c: observe(table, d, h, c) for c in COHORTS}
                for d in sorted(table)
                if d + h * DAY <= max(table)
            }
        print("Replayed", name, flush=True)
    return out


def mask(days):
    return sum(1 << (d - 1) for d in set(days))


def window(lo, hi):
    return (1 << hi) - (1 << (lo - 1))


def calendars(h, b):
    return [
        slots for n in range(1, b + 1) for slots in combinations(range(1, h + 1), n)
    ]


def allocate(terms, h, b):
    """The planner sees only [first day, last day, item count]."""
    counts = Counter()
    for a, z, n in terms:
        counts[a, z] += n
    need(counts and h in (3, 7) and b in (1, 2))
    starts = sorted({a for a, _ in counts})

    def priority(days, retry):
        hits = again = 0
        for (lo, hi), n in counts.items():
            count = (mask(days) & window(lo, hi)).bit_count()
            hits += n * (count > 0)
            again += n * (count > 1)
        return -hits, -again if retry else 0, len(days), days

    options = calendars(h, b)
    return {
        "first": tuple(range(1, b + 1)),
        "spread": tuple(round((h + 1) * j / (b + 1)) for j in range(1, b + 1)),
        "launch": tuple(range(starts[0], min(h + 1, starts[0] + b))),
        "starts": tuple(starts[:b]),
        "pack": min(options, key=lambda t: priority(t, False)),
        "retry": min(options, key=lambda t: priority(t, True)),
    }


def hindsight(block, h, b):
    def priority(days):
        m = mask(days)
        hits = sum(n for _, _, trace, n in block if m & trace)
        return -hits, len(days), days

    return min(calendars(h, b), key=priority)


def score(block, days):
    out = Counter(reads=len(days), covered=0, hits=0, first=0)
    ticks = mask(days)
    for lo, hi, found, n in block:
        if ticks & window(lo, hi):
            out["covered"] += n
        if ticks & found:
            out["hits"] += n
            if ticks & (found & -found):
                out["first"] += n
    return out


def report(cases, h):
    counts = Counter(
        dict.fromkeys(
            (
                "days",
                "future",
                "same_start",
                "ambiguous",
                "branches",
                "multi",
                "distinct",
                "items",
                "observed",
            ),
            0,
        )
    )
    rows = {
        str(b): {rule: Counter(reads=0, covered=0, hits=0, first=0) for rule in RULES}
        for b in (1, 2)
    }
    for case in cases:
        need(set(case) == {"branches", "future", "same_start", "ambiguous"})
        for k in ("future", "same_start", "ambiguous"):
            need(type(case[k]) is int and case[k] >= 0)
            counts[k] += case[k]
        counts["days"] += 1
        need(
            isinstance(case["branches"], list)
            and case["branches"] == sorted(case["branches"])
        )
        total = 0
        for block in case["branches"]:
            need(block and block == sorted(block))
            need(len({(lo, hi, m) for lo, hi, m, _ in block}) == len(block))
            for lo, hi, m, n in block:
                need(all(type(x) is int for x in (lo, hi, m, n)))
                need(
                    1 <= lo <= hi <= h and m >= 0 and not m & ~window(lo, hi) and n > 0
                )
            size = sum(n for _, _, _, n in block)
            total += size
            counts.update(
                branches=1,
                multi=int(size > 1),
                items=size,
                distinct=int(len({a for a, _, _, _ in block}) > 1),
                observed=sum(n for _, _, m, n in block if m),
            )
            for b in (1, 2):
                choices = allocate([(lo, hi, n) for lo, hi, _, n in block], h, b)
                choices["oracle"] = hindsight(block, h, b)
                for rule, days in choices.items():
                    need(
                        1 <= len(days) <= b
                        and list(days) == sorted(set(days))
                        and days[0] > 0
                        and days[-1] <= h
                    )
                    rows[str(b)][rule].update(score(block, days))
        need(case["same_start"] <= min(case["future"], total))
    for methods in rows.values():
        for r in methods.values():
            need(
                r["first"]
                <= r["hits"]
                <= methods["oracle"]["hits"]
                <= counts["observed"]
            )
            need(
                r["hits"]
                <= r["covered"]
                <= methods["pack"]["covered"]
                <= counts["items"]
            )
    return {
        "counts": dict(counts),
        "arms": {k: {r: dict(row) for r, row in v.items()} for k, v in rows.items()},
    }


def summarize(data):
    meta = json.loads(panel.OUT.read_bytes())["source"]
    need(set(data) == set(ANCHORS))
    result = {}
    for name, anchor in ANCHORS.items():
        days = [date.fromisoformat(x["date"]) for x in meta[name]["days"]]
        need(set(data[name]) == {"3", "7"})
        result[name] = {}
        for horizon, records in data[name].items():
            h = int(horizon)
            need(set(records) == {str(d) for d in days if d + h * DAY <= max(days)})
            for start, values in records.items():
                need(set(values) == set(COHORTS))
                observed = mask(
                    [
                        (d - date.fromisoformat(start)).days
                        for d in days
                        if 1 <= (d - date.fromisoformat(start)).days <= h
                    ]
                )
                for case in values.values():
                    need(
                        all(
                            not m & ~observed
                            for row in case["branches"]
                            for _, _, m, _ in row
                        )
                    )
            for c in COHORTS:
                result[name][c + "_" + horizon] = report(
                    [day[c] for day in records.values()], h
                )
                if h == 7:
                    result[name][c + "_anchor"] = report([records[anchor][c]], h)
    return result


def serialize(doc):
    return json.dumps(
        doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def verify(doc):
    need(set(doc) == {"sources", "data", "summary"})
    need(doc["sources"] == sources())
    result = summarize(doc["data"])
    need(serialize(doc["summary"]) == serialize(result))
    return result


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        before = sources()
        data = extract()
        measured = {"sources": before, "data": data, "summary": summarize(data)}
        verify(measured)
        if args == ["--measure"]:
            with FILE.open("x") as f:
                print(serialize(measured), file=f)
        else:
            need(serialize(measured) == serialize(json.loads(FILE.read_bytes())))
    results = verify(json.loads(FILE.read_bytes()))
    for name, values in results.items():
        print(name, values["item_anchor"]["counts"])


if __name__ == "__main__":
    main()
