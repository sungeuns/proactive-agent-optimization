"""Two planned reads of anonymous seller offers. Rebuild from the daily projection."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from hashlib import sha256
from itertools import groupby, product
from pathlib import Path

from docs.downloads import offerwatch_rate as tool
from tools.sale_times import unique

from . import patrol_history as source

OUT = source.ROOT / "results/markup-market.json"
PLAN = source.ROOT / "research/markup-market-plan.ko.md"
ROWS_SHA = "38aa58ae01808e6a3c1cd03429d2b408469ec59cf6e12b1a57bc2e79e7aeeb16"
PIN = "574bf5946363c6667a050171ae0de3e6d0cffcdd49b139199af98d3b7a671083"
METHODS = (
    "first",
    "registered_gap",
    "reserve",
    "current",
    "one_read_old",
    "second",
    "retry",
)
COMPARISONS = (
    ("current", "registered_gap"),
    ("registered_gap", "first"),
    ("current", "first"),
    ("reserve", "first"),
    ("current", "reserve"),
)
BOUNDS = ("current_vs_registered_gap", "registered_gap_vs_first")
TARGETS = (1, 5, 10)


def need(cond):
    if not cond:
        raise ValueError("Inconsistent market replay")


def enroll(days, end):
    """Plan two dates for every registration. Never substitute a later observed value."""
    free = {}
    for d, (_, offers, _) in sorted(days.items()):
        if d + 2 > end:
            break
        for seller, row in offers.items():
            if isinstance(row, str) or free.get(seller, d) > d:
                continue
            first = seller not in free
            free[seller] = d + 3
            observations = []
            for day in (d + 1, d + 2):
                if day not in days:
                    value = "no_page"
                else:
                    value = days[day][1].get(seller, "absent")
                    if not isinstance(value, str):
                        value = "flags" if value[2:] != row[2:] else value[:2]
                observations.append(value)
            yield seller, first, row[:2], observations


def mask(value, limit, gap):
    if isinstance(value, str):
        return None
    p, s = value
    return (p <= limit, p + gap <= limit, p + s <= limit)


def possible(positive, can_cover, paid):
    # Each mask means unit may fit, registered estimate may fit, true sum fits.
    # If the budget covers the old rate plus one cent, choose unit=1 for
    # registered eligibility. If paid, unit=budget misses the registered limit.
    yield (False, False, False)
    if positive:
        for success in (False, True):
            if can_cover:
                yield (True, True, success)
            if paid:
                yield (True, False, success)


@lru_cache(maxsize=512)
def bounds(positive, can_cover, paid, left, right):
    """Independent unknown prices on each missing day, never on an observed day."""
    choices = tuple(possible(positive, can_cover, paid))
    deltas = []
    for (u, r, t), (_, rr, tt) in product(
        [left] if left else choices, [right] if right else choices
    ):
        actual = int(t or tt)
        registered = int(t if r else (rr and tt))
        immediate = int(t or (not u and tt))
        deltas.append((actual - registered, registered - immediate))
    return tuple((min(values), max(values)) for values in zip(*deltas, strict=True))


def partial(first, pair, limit):
    gap = first[1]
    return bounds(limit > 0, limit > gap, gap > 0, *(mask(v, limit, gap) for v in pair))


def pattern(rows, limit):
    """All comparisons used by the listed policies in a two-read trace."""
    (_, gap), (p1, s1), (p2, s2) = rows
    return (
        p1 <= limit,
        p1 + gap <= limit,
        p1 + s1 <= limit,
        p2 <= limit,
        p2 + gap <= limit,
        p2 + s1 <= limit,
        p2 + s2 <= limit,
    )


def evaluate(rows, limit):
    history = [{"unit": p, "shipping": s, "total": p + s} for p, s in rows]
    return {m: tool.score(history, m, limit) for m in METHODS}


class Replay:
    def __init__(self):
        self.cohort = Counter(planned=0, complete=0, one_missing=0, both_missing=0)
        self.absent = Counter()
        self.ranges = [[0, 0], [0, 0]]
        self.groups = defaultdict(Counter)
        self.examples = {}
        self.sellers = Counter()
        self.products = Counter()
        self.events = Counter()

    def add(self, sku, seller, first, registration, pair):
        self.cohort["planned"] += 1
        missing = [x for x in pair if isinstance(x, str)]
        self.absent.update(missing)
        self.cohort[("complete", "one_missing", "both_missing")[len(missing)]] += 1
        p0, fee = registration
        limit = (p0 + fee) * 95 // 100
        for acc, (lo, hi) in zip(
            self.ranges, partial(registration, pair, limit), strict=True
        ):
            acc[0] += lo
            acc[1] += hi
        if missing:
            return
        rows = (registration, *pair)
        for pct in TARGETS:
            cap = (p0 + fee) * (100 - pct) // 100
            key = pattern(rows, cap)
            if key not in self.examples:
                self.examples[key] = evaluate(rows, cap)
            self.groups[str(pct)][key] += 1
            if first and pct == 5:
                self.groups["first_only"][key] += 1
        a, b = pair
        if min(sum(a), sum(b)) <= limit:
            unit, rate = a if sum(a) <= limit else b
            category = (
                "both_lower"
                if unit < p0 and rate < fee
                else "unit_lower"
                if unit < p0
                else "rate_lower"
            )
            self.events[category] += 1
            self.events["unit_equal"] += int(unit == p0)
            scores = self.examples[pattern(rows, limit)]
            if not scores["registered_gap"]["hits"]:
                self.products[sku] += 1
                self.sellers[seller] += 1
                need(a[1] != fee or b[1] != fee)
                self.events["rescued_with_same_unit"] += int(unit == p0)

    def summary(self, patterns):
        counts = {
            m: Counter(eligible=0, hits=0, first_hit=0, checks=0) for m in METHODS
        }
        paired = {a + "_vs_" + b: Counter(gained=0, lost=0) for a, b in COMPARISONS}
        for key, n in patterns.items():
            scores = self.examples[key]
            for name, result in scores.items():
                counts[name].update({k: value * n for k, value in result.items()})
            for a, b in COMPARISONS:
                change = scores[a]["hits"] - scores[b]["hits"]
                record = paired[a + "_vs_" + b]
                record["gained"] += n * (change > 0)
                record["lost"] += n * (change < 0)
        return {"watches": sum(patterns.values()), "policies": counts, "paired": paired}

    def finish(self):
        return {
            "enrollment": self.cohort,
            "unobserved": dict(sorted(self.absent.items())),
            "all_bounds": dict(zip(BOUNDS, self.ranges, strict=True)),
            "changes_5pct": self.events,
            "current_only_vs_registered_5pct": {
                key: {
                    "unique": len(v),
                    "largest": max(v.values(), default=0),
                    "total": sum(v.values()),
                }
                for key, v in (("products", self.products), ("sellers", self.sellers))
            },
            "complete": {
                k: self.summary(self.groups[k]) for k in ("1", "5", "10", "first_only")
            },
        }


def metadata():
    return {
        "credit": source.CREDIT,
        "archive_sha256": source.ZIP_SHA,
        "daily_tsv_sha256": ROWS_SHA,
        "plan_sha256": source.digest(PLAN),
        "reader_sha256": source.digest(Path(source.__file__)),
        "policy_sha256": source.digest(Path(tool.__file__)),
        "scope": "observed listing price plus shipping, no checkout or alert records",
    }


def scan(visit):
    reference = source.verified()["panels"]
    seen = set()
    sizes = Counter()
    digest = sha256()

    def lines(stream):
        for line in stream:
            digest.update(line)
            if not line.startswith(b"#"):
                yield line.rstrip(b"\n").split(b"\t")

    with gzip.open(source.CACHE, "rb") as stream:
        for (code, sku), group in groupby(lines(stream), lambda r: (r[0], r[1])):
            panel = int(code)
            need((panel, sku) not in seen)
            seen.add((panel, sku))
            lo, hi = (
                (date.fromisoformat(s) - source.DAY0).days
                for s in source.WINDOWS[panel]
            )
            days = {d: data for d, data in source.parse(group).items() if lo <= d <= hi}
            sizes[panel] += sum(v[2] for v in days.values())
            for args in enroll(days, hi):
                visit(panel, sku, *args)
    need(digest.hexdigest() == ROWS_SHA)
    for i in source.WINDOWS:
        need(sizes[i] == reference[str(i)]["paper"]["sizes"]["rows"])
    return sizes


def rebuild():
    panels = {k: Replay() for k in source.WINDOWS}
    sizes = scan(lambda panel, *args: panels[panel].add(*args))
    result = {}
    for i, r in panels.items():
        result[str(i)] = {
            "dates": list(source.WINDOWS[i]),
            "rows": sizes[i],
            **r.finish(),
        }
    return {**metadata(), "panels": result}


def validate(doc):
    need(doc == {**metadata(), "panels": doc["panels"]})
    need(set(doc["panels"]) == {"1", "2"})
    for key, panel in doc["panels"].items():
        need(panel["dates"] == list(source.WINDOWS[int(key)]))
        need(
            panel["rows"] == source.verified()["panels"][key]["paper"]["sizes"]["rows"]
        )
        e = panel["enrollment"]
        need(set(e) == {"planned", "complete", "one_missing", "both_missing"})
        need(
            all(
                type(c) is int and c >= 0
                for c in (*e.values(), *panel["unobserved"].values())
            )
        )
        need(
            set(panel["unobserved"])
            <= {"no_page", "absent", "flags", "conflict", "noFlags", "noFee", "noPrice"}
        )
        need(0 < e["complete"] <= e["planned"] <= panel["rows"])
        need(e["planned"] == e["complete"] + e["one_missing"] + e["both_missing"])
        need(
            sum(panel["unobserved"].values())
            == e["one_missing"] + 2 * e["both_missing"]
        )
        hits = []
        need(set(panel["complete"]) == {"1", "5", "10", "first_only"})
        for pct in ("1", "5", "10", "first_only"):
            block = panel["complete"][pct]
            n = block["watches"]
            need(n == e["complete"] if pct != "first_only" else 0 < n <= e["complete"])
            policies = block["policies"]
            need(set(block["paired"]) == {a + "_vs_" + b for a, b in COMPARISONS})
            need(set(policies) == set(METHODS))
            eligible = policies["current"]["eligible"]
            for policy, r in policies.items():
                need(set(r) == {"checks", "eligible", "hits", "first_hit"})
                need(all(type(c) is int for c in r.values()))
                need(
                    r["eligible"] == eligible <= n
                    and 0 <= r["first_hit"] <= r["hits"] <= eligible
                )
                need(r["hits"] <= r["checks"] <= n * (2 if policy == "retry" else 1))
            for policy in ("current", "retry"):
                need(
                    policies[policy]["hits"]
                    == policies[policy]["first_hit"]
                    == eligible
                )
            need(policies["current"]["checks"] == eligible)
            for a, b in COMPARISONS:
                record = block["paired"][a + "_vs_" + b]
                x, y = policies[a]["hits"], policies[b]["hits"]
                need(0 <= record["gained"] <= min(x, eligible - y))
                need(0 <= record["lost"] <= min(y, eligible - x))
                need(x - y == record["gained"] - record["lost"])
            if pct != "first_only":
                hits.append(eligible)
        need(hits == sorted(hits, reverse=True))
        main = panel["complete"]["5"]
        need(set(panel["all_bounds"]) == set(BOUNDS))
        need(panel["all_bounds"][BOUNDS[0]][0] == main["paired"][BOUNDS[0]]["gained"])
        for name, (lo, hi) in panel["all_bounds"].items():
            row = main["paired"][name]
            delta = row["gained"] - row["lost"]
            need(
                delta - (e["planned"] - e["complete"])
                <= lo
                <= hi
                <= delta + (e["planned"] - e["complete"])
            )
        changes = panel["changes_5pct"]
        need(
            sum(changes[k] for k in ("both_lower", "unit_lower", "rate_lower"))
            == hits[1]
        )
        need(0 <= changes["unit_equal"] <= changes["rate_lower"])
        need(
            0
            <= changes["rescued_with_same_unit"]
            <= min(changes["unit_equal"], main["paired"][BOUNDS[0]]["gained"])
        )
        need(set(panel["current_only_vs_registered_5pct"]) == {"products", "sellers"})
        for v in panel["current_only_vs_registered_5pct"].values():
            need(v["unique"] >= 1)
            need(0 < v["largest"] <= v["total"] == main["paired"][BOUNDS[0]]["gained"])
            need(v["largest"] + v["unique"] - 1 <= v["total"])
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Recompute from the pinned local daily projection.",
    )
    args = parser.parse_args()
    need(source.digest(OUT) == PIN)
    recorded = validate(json.loads(OUT.read_bytes(), object_pairs_hook=unique))
    if args.raw:
        need(recorded == validate(rebuild()))
    for panel, p in recorded["panels"].items():
        print(panel, p["enrollment"], p["complete"]["5"]["paired"][BOUNDS[0]])


if __name__ == "__main__":
    main()
