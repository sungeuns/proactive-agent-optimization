"""Measure how a missing or unreadable promotion can affect unrelated products."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from tools.sale_times import require, unique

from . import lantern_return_history as r

OUT = r.OUT.with_name("lantern-islands-history.json")
PLAN = r.PLAN.with_name("lantern-islands-history-plan.ko.md")
PIN = "be2b6e4cb389194f5015ce9aabffab7762bf4e0a1d7fb9cceeab0605d76149a0"
RISK_PLAN = PLAN.with_name("lantern-islands-history-risk-plan.ko.md")
RATES = (1, 10, 50)
ABSENCE = ("whole", "both", "bins", "item")
SCALE = 1_000_000
BASE = ("live", "eligible", "active_notices", "active_links")
SCOPES = ("whole", "both", "current", "bins", "item")
WEIGHTS = ("notices", "links")
DETAIL = (
    "elapsed",
    "unknown",
    "unknown_links",
    "partial_removals",
    "inside",
    "cross",
    "unseen_notice",
    "unseen_item",
    "unseen_both",
    "uniform",
    "false_unique",
    "current_components",
    "largest_component",
    "both_components",
    "both_largest",
    "segments",
    "shared_notices",
    "all_bins",
    "absent_whole",
    "unknown_whole",
    "unknown_both",
    "unknown_bins",
    "unknown_item",
)
FIELDS = (
    BASE
    + DETAIL
    + tuple(f"risk{rate}_{scope}_micro" for rate in RATES for scope in ABSENCE)
    + tuple(
        f"{weight}_{scope}{suffix}"
        for weight in WEIGHTS
        for scope in SCOPES
        for suffix in ("", "_micro")
    )
)


def sources():
    return {
        file.name: r.w.digest(file)
        for file in (r.OUT, Path(r.__file__), PLAN, RISK_PLAN)
    }


def components(members):
    """Return the notice and item labels of connected components, including chains."""
    parent = {p: p for p in members}
    owner = {}

    def root(p):
        while parent[p] != p:
            parent[p] = parent[parent[p]]
            p = parent[p]
        return p

    for p, items in members.items():
        require(items)
        for item in items:
            q = owner.setdefault(item, p)
            if p != q:
                parent[root(p)] = root(q)
    notices = {p: root(p) for p in members}
    items = {c: notices[p] for c, p in owner.items()}
    require(all(items[c] == notices[p] for p, codes in members.items() for c in codes))
    return notices, items


def slot(code):
    # 10,000 is divisible by 16. Preserve distinct string identities elsewhere.
    return int(code[-4:]) % 16


def union(old, now):
    return {p: old.get(p, set()) | now.get(p, set()) for p in old.keys() | now.keys()}


def topology(old, gains):
    labels, item_labels = components(old)
    counts = Counter()
    for pid, item in gains:
        if pid not in old:
            kind = "unseen_both" if item not in item_labels else "unseen_notice"
        elif item not in item_labels:
            kind = "unseen_item"
        else:
            kind = "inside" if labels[pid] == item_labels[item] else "cross"
        counts[kind] += 1
    return counts


@lru_cache(maxsize=1024)
def risk(count, rate):
    """Probability in millionths of at least one failure, with exact integer rounding."""
    require(type(count) is int and count >= 0 and rate in (*RATES, 100))
    denominator = 100**count
    return (
        (denominator - (100 - rate) ** count) * SCALE + denominator // 2
    ) // denominator


def absences(start, end, both, eligible):
    """Stress unknown disappearance, keeping scheduled expiry separate."""
    old, now = start.members, end.members
    elapsed, unknown = set(), set()
    for pid in old.keys() - now.keys():
        (elapsed if start.index[pid][1] <= str(end.day) else unknown).add(pid)
    removed = sum(len(old[p] - now[p]) for p in old.keys() & now.keys())
    blocked = Counter(both[p] for p in unknown)
    affected = Counter(item for p in unknown for item in old[p])
    bins = Counter(b for p in unknown for b in {slot(item) for item in old[p]})
    results = Counter(
        elapsed=len(elapsed),
        unknown=len(unknown),
        partial_removals=removed,
        unknown_links=sum(affected.values()),
        absent_whole=len(eligible) if elapsed or unknown else 0,
    )
    for pid, item in eligible:
        counts = (len(unknown), blocked[both[pid]], bins[slot(item)], affected[item])
        for name, n in zip(ABSENCE, counts, strict=True):
            results["unknown_" + name] += int(n > 0)
            require(risk(n, 100) == SCALE * int(n > 0))
            for rate in RATES:
                results[f"risk{rate}_{name}_micro"] += risk(n, rate)
    return results


def collateral(now, current, both, zones, eligible, weight):
    """Exhaustive affected opportunities minus the failed campaign itself."""
    require(weight in WEIGHTS)
    weights = {p: 1 if weight == "notices" else len(items) for p, items in now.items()}
    full = sum(weights.values())
    active, bound, bins = Counter(), Counter(), Counter()
    for p, w in weights.items():
        active[current[p]] += w
        bound[both[p]] += w
        for b in zones[p]:
            bins[b] += w
    losses = Counter()
    for p, item in eligible:
        own = weights[p]
        losses["whole"] += full - own
        losses["current"] += active[current[p]] - own
        losses["both"] += bound[both[p]] - own
        losses["bins"] += bins[slot(item)] - own
        # All other active notices lack this item by eligibility construction.
    require(full or not eligible)
    results = {}
    for name in SCOPES:
        key = weight + "_" + name
        results[key] = losses[name]
        # Fixed-point expected lost links if one failure occurs in this window.
        results[key + "_micro"] = (
            (losses[name] * SCALE + full // 2) // full if full else 0
        )
    return results


def measure(start, end):
    old, now = start.members, end.members
    require(
        start.day < end.day
        and old.keys() == start.index.keys()
        and now.keys() == end.index.keys()
    )
    current, _ = components(now)
    both, _ = components(union(old, now))
    zones = {p: {slot(c) for c in items} for p, items in now.items()}
    active = Counter(c for codes in now.values() for c in codes)
    require({c for c, n in active.items() if n > 1} == end.multiple)
    gains = r.additions(start, end)
    uniform = {(p, c) for p, c in gains if p in end.uniform}
    eligible = {(p, c) for p, c in uniform if active[c] == 1}
    # Every such two-way overlap has one failure that could create false uniqueness.
    false_unique = sum(active[c] == 2 for _, c in uniform)
    freq = Counter(current.values())
    union_freq = Counter(both[p] for p in now)
    row = Counter(
        live=len(gains),
        eligible=len(eligible),
        active_notices=len(now),
        active_links=sum(map(len, now.values())),
        uniform=len(uniform),
        false_unique=false_unique,
        current_components=len(freq),
        largest_component=max(freq.values(), default=0),
        both_components=len(union_freq),
        both_largest=max(union_freq.values(), default=0),
        segments=sum(map(len, zones.values())),
        shared_notices=sum(len(v) > 1 for v in zones.values()),
        all_bins=sum(len(v) == 16 for v in zones.values()),
    )
    row.update(topology(old, gains))
    row.update(absences(start, end, both, eligible))
    for weight in WEIGHTS:
        row.update(collateral(now, current, both, zones, eligible, weight))
    return [row[k] for k in FIELDS]


def windows(calendar, gap):
    first, last = min(calendar), max(calendar)
    result = {}
    for i in range(gap, (last - first).days + 1):
        end = first + timedelta(days=i)
        dates = [calendar.get(end - timedelta(days=j), {}) for j in range(gap, -1, -1)]
        common = set(dates[0]).intersection(*dates[1:])
        result[str(end)] = sorted(
            measure(dates[0][key], dates[-1][key]) for key in common
        )
    return result


def gather():
    manifest = r.w.h.verify(
        json.loads(r.w.h.OUT.read_bytes(), object_pairs_hook=unique)
    )["sellers"]
    sellers = {}
    for seller in r.w.h.SELLERS:
        calendar = r.archive(manifest[seller]["files"], seller)
        sellers[seller] = {str(gap): windows(calendar, gap) for gap in r.DAYS}
        del calendar
    return {
        "sources": sources(),
        "license": "CC BY-NC-SA 3.0 IGO",
        "fields": list(FIELDS),
        "scale": SCALE,
        "sellers": sellers,
        "summary": combined(sellers),
    }


def summarize(rows):
    numbers = [dict(zip(FIELDS, row, strict=True)) for row in rows]
    values = Counter(dict.fromkeys(FIELDS, 0))
    for note in numbers:
        values.update(note)
    return {
        "windows": len(rows),
        "with_unknown": sum(x["unknown"] > 0 for x in numbers),
        "with_eligible": sum(x["eligible"] > 0 for x in numbers),
        "with_both": sum(x["eligible"] > 0 and x["unknown"] > 0 for x in numbers),
        "with_expiry_only": sum(
            x["elapsed"] > 0 and x["unknown"] == 0 for x in numbers
        ),
        "with_large_component": sum(
            x["largest_component"] * 2 > x["active_notices"] for x in numbers
        ),
        **values,
    }


def combined(sellers):
    return {
        str(gap): summarize(
            [
                row
                for s in sellers.values()
                for group in s[str(gap)].values()
                for row in group
            ]
        )
        for gap in r.DAYS
    }


def verify_row(row):
    require(len(row) == len(FIELDS) and all(type(v) is int and v >= 0 for v in row))
    s = dict(zip(FIELDS, row, strict=True))
    n = s["active_notices"]
    require(
        s["eligible"] + s["false_unique"]
        <= s["uniform"]
        <= s["live"]
        <= s["active_links"]
    )
    require(
        sum(
            s[k]
            for k in ("inside", "cross", "unseen_notice", "unseen_item", "unseen_both")
        )
        == s["live"]
    )
    require(s["both_components"] <= s["current_components"] <= n)
    require(s["largest_component"] <= s["both_largest"] <= n)
    require((s["current_components"] == 0) == (s["largest_component"] == 0) == (n == 0))
    require((s["both_components"] == 0) == (s["both_largest"] == 0) == (n == 0))
    require(s["current_components"] + s["largest_component"] <= n + 1)
    require(s["both_components"] + s["both_largest"] <= n + 1)
    require(s["all_bins"] <= s["shared_notices"] <= n)
    require(
        n + s["shared_notices"] + 14 * s["all_bins"]
        <= s["segments"]
        <= min(16 * n, s["active_links"])
    )
    require(s["absent_whole"] == (s["eligible"] if s["unknown"] or s["elapsed"] else 0))
    require(s["unknown_whole"] == (s["eligible"] if s["unknown"] else 0))
    require(
        s["unknown"] <= s["unknown_links"]
        and (s["unknown"] == 0) == (s["unknown_links"] == 0)
    )
    require(s["unknown_item"] <= s["unknown_bins"] <= s["unknown_whole"])
    require(s["unknown_item"] <= s["unknown_both"] <= s["unknown_whole"])
    for scope in ABSENCE:
        rates = [s[f"risk{p}_{scope}_micro"] for p in RATES]
        require(rates == sorted(rates) and rates[-1] <= s["unknown_" + scope] * SCALE)
    for rate in RATES:
        whole, both, bins, item = (s[f"risk{rate}_{scope}_micro"] for scope in ABSENCE)
        require(item <= both <= whole and item <= bins <= whole)
        require(whole == s["eligible"] * risk(s["unknown"], rate))
    require(s["notices_whole"] == (n - 1) * s["eligible"])
    for weight in WEIGHTS:
        scale = s["active_" + weight]
        key = weight + "_"
        require(s[key + "item"] == 0)
        require(
            s[key + "current"]
            <= s[key + "both"]
            <= s[key + "whole"]
            <= s["eligible"] * scale
        )
        require(s[key + "bins"] <= s[key + "whole"])
        for scope in SCOPES:
            amount = s[key + scope]
            require(
                s[key + scope + "_micro"]
                == ((amount * SCALE + scale // 2) // scale if scale else 0)
            )
    return s


def check(data):
    prior = r.load()
    require(data["sources"] == sources() and data["license"] == prior["license"])
    require(data["fields"] == list(FIELDS) and data["scale"] == SCALE)
    sellers = data["sellers"]
    require(sellers.keys() == prior["sellers"].keys())
    for seller, groups in sellers.items():
        ref = prior["sellers"][seller]
        require(groups.keys() == ref.keys())
        for gap, days in groups.items():
            old = ref[gap]["windows"]
            require(days.keys() == old.keys())
            for date, rows in days.items():
                require(rows == sorted(rows))
                for row in rows:
                    verify_row(row)
                expected = sorted(
                    [row[r.FIELDS.index(k)] for k in BASE] for row in old[date]["rows"]
                )
                require(sorted(row[: len(BASE)] for row in rows) == expected)
    require(data["summary"] == combined(sellers))
    return data


def load():
    require(r.w.digest(OUT) == PIN)
    return check(json.loads(OUT.read_bytes(), object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = load()
    if args.replay:
        require(check(gather()) == doc)
    for d, s in doc["summary"].items():
        print(
            d,
            "day gap,",
            s["eligible"],
            "new single links, held with ambiguous disappearance",
            {k: s["unknown_" + k] for k in ("whole", "both", "bins", "item")},
        )


if __name__ == "__main__":
    main()
