"""Measure how often prior delivery quotes diverge across one seller's items."""

import argparse
import gzip
import hashlib
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import date
from itertools import groupby, pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from . import patrol_history as patrol

OUT = patrol.OUT.with_name("lantern-tag-panel.json")
PLAN = patrol.PLAN.with_name("lantern-tag-panel-plan.ko.md")
WORK = patrol.SOURCE.parent / "tag-panel"
PIN = "f3a620bd5d1a6b9d6a73a7a66a15855197f7fccb2d0dc78ebace7b803d566d0a"
DAYS = (1, 3, 7)
TARGETS = (1, 5, 10)
SCOPES = (
    "seller",
    "prior_fee",
    "half_hour",
    "five_minutes",
    "same_price",
    "same_price_half_hour",
    "same_second",
    "same_price_second",
)
OUTCOMES = {
    "after_panel",
    "unseen",
    "no_panel_date",
    "different_five",
    "changed_context",
    "same",
    "different_lower",
    "restored",
    "higher",
}


def require(condition):
    if not condition:
        raise ValueError("Inconsistent daily shipping evidence")


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, separators=(",", ":")) + "\n").encode()


def day_number(value):
    return (date.fromisoformat(value) - patrol.DAY0).days


class Edge(NamedTuple):
    product: int
    price: int
    old: int
    new: int
    first: int
    second: int

    @property
    def saves_five(self):
        return (self.old - self.new) * 100 >= (self.price + self.old) * 5


def follow(calendar, day, end, before, after):
    """Observe each horizon directly. No filling gaps between observations."""
    if day > end:
        return "after_panel"
    if day not in calendar:
        return "unseen"
    now = calendar[day][1]
    if now[0] != after[0] or now[2:] != after[2:]:
        return "changed_context"
    if now[1] == after[1]:
        return "same"
    if (before[1] - now[1]) * 100 >= (before[0] + before[1]) * 5:
        return "different_five"
    if now[1] < before[1]:
        return "different_lower"
    return "restored" if now[1] == before[1] else "higher"


def direction(old, new):
    return "down" if new < old else "up" if new > old else "flat"


def level(before, now):
    cut = (before - now) * 100 // before
    return 10 if cut >= 10 else 5 if cut >= 5 else 1 if cut >= 1 else 0


def transition(a, b):
    before = a[0] + a[1]
    return (
        "fixed" if a[2:] == b[2:] else "different",
        direction(a[0], b[0]),
        direction(a[1], b[1]),
        level(before, b[0] + a[1]),
        level(before, b[0] + b[1]),
    )


def collect(panel, lo, hi):
    """Keep anonymous in-memory joins only until all products have been scanned."""
    buckets = defaultdict(list)
    pending = []
    dates = set()
    drops = Counter()
    audit = Counter()
    moves = Counter()
    direct = defaultdict(Counter)
    affected = Counter()
    items = Counter()
    for product, days in panel:
        history = defaultdict(dict)
        for day, (stamp, offers, _) in days.items():
            if lo <= day <= hi:
                dates.add(day)
                for seller, record in offers.items():
                    if not isinstance(record, str):
                        history[seller][day] = (stamp, record)
                        audit["valid"] += 1
        for seller, timeline in history.items():
            for d0, d1 in pairwise(sorted(timeline)):
                t0, a = timeline[d0]
                t1, b = timeline[d1]
                if d1 != d0 + 1:
                    continue
                moves[transition(a, b)] += 1
                if a[2:] != b[2:]:
                    continue
                audit["pairs"] += 1
                for target in TARGETS:
                    cap = (a[0] + a[1]) * (100 - target) // 100
                    if b[0] + b[1] <= cap:
                        direct[str(target)]["qualifying"] += 1
                        if b[0] + a[1] > cap:
                            direct[str(target)]["missed"] += 1
                    elif b[0] + a[1] <= cap:
                        direct[str(target)]["false_candidates"] += 1
                if a[0] != b[0]:
                    continue
                flags = int(a[2]) + 2 * int(a[3])
                edge = Edge(product, a[0], a[1], b[1], t0, t1)
                buckets[seller, d1, flags].append(edge)
                if a[1] != b[1]:
                    affected[seller] += 1
                    items[product] += 1
                if b[1] < a[1]:
                    trace = tuple(follow(timeline, d1 + age, hi, a, b) for age in DAYS)
                    pending.append((d1, edge.saves_five, b[1] == 0, trace))
    for d1, five, free, trace in pending:
        trace = tuple(
            "no_panel_date"
            if outcome == "unseen" and d1 + age not in dates
            else outcome
            for age, outcome in zip(DAYS, trace, strict=True)
        )
        drops[five, free, trace] += 1
    audit["coverage"] = len(dates)
    audit["sellers_with_change"] = len(affected)
    audit["largest_seller"] = max(affected.values(), default=0)
    audit["products_with_change"] = len(items)
    audit["largest_product"] = max(items.values(), default=0)
    return buckets, drops, audit, [[*k, n] for k, n in sorted(moves.items())], direct


def strata(row, mode):
    if mode == "seller":
        return ()
    if mode == "prior_fee":
        return row.old
    if mode == "same_second":
        return row.old, row.first, row.second
    if mode == "same_price_second":
        return row.old, row.price, row.first, row.second
    if mode == "same_price":
        return row.old, row.price
    if mode == "same_price_half_hour":
        return row.old, row.price, row.first // 1800, row.second // 1800
    require(mode in ("half_hour", "five_minutes"))
    width = 1800 if mode == "half_hour" else 300
    return row.old, row.first // width, row.second // width


def shape(rows):
    current = Counter()
    fall = rise = free = five = 0
    for edge in rows:
        current[edge.new] += 1
        if edge.new < edge.old:
            fall += 1
            free += edge.new == 0
            five += edge.saves_five
        elif edge.new > edge.old:
            rise += 1
    return (len(rows), fall, rise, free, five, len(rows) - max(current.values()))


def tabulate(buckets):
    counts = {mode: Counter() for mode in SCOPES}
    sellers = {mode: Counter() for mode in SCOPES}
    products = {mode: set() for mode in SCOPES}
    changed_sellers = {mode: set() for mode in SCOPES}
    for (seller, _, _), in_scope in buckets.items():
        base = shape(in_scope)
        if base[0] == 1:
            for tally in counts.values():
                tally[base] += 1
            continue
        for mode in SCOPES:
            parts = defaultdict(list)
            for item in in_scope:
                parts[strata(item, mode)].append(item)
            for rows in parts.values():
                stats = base if len(rows) == len(in_scope) else shape(rows)
                counts[mode][stats] += 1
                n, down, up, _, _, wrong = stats
                if n > 1 and down + up > 0:
                    changed_sellers[mode].add(seller)
                    if wrong:
                        sellers[mode][seller] += 1
                        products[mode].update(item.product for item in rows)
    return {
        mode: {
            "histogram": [[*entry, n] for entry, n in sorted(counts[mode].items())],
            "changed_sellers": len(changed_sellers[mode]),
            "split_sellers": len(sellers[mode]),
            "most_splits_one_seller": max(sellers[mode].values(), default=0),
            "split_products": len(products[mode]),
        }
        for mode in SCOPES
    }


def crosscheck(buckets):
    """Separate SQL aggregation over numeric fee pairs in a memory-only database."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("CREATE TABLE obs(g INTEGER, prior INTEGER, now INTEGER)")
        db.executemany(
            "INSERT INTO obs VALUES(?,?,?)",
            (
                (i, r.old, r.new)
                for i, rows in enumerate(buckets.values())
                for r in rows
            ),
        )
        summary = db.execute("""
          WITH rates AS (
           SELECT g,prior,now,count(*) AS n FROM obs GROUP BY g,prior,now
          ), cohorts AS (
           SELECT g,prior,sum(n) AS n,sum(iif(prior<>now,n,0)) AS changed,
                   sum(n)-max(n) AS wrong
           FROM rates GROUP BY g,prior HAVING sum(n)>1
          )
          SELECT count(*),coalesce(sum(n),0),coalesce(sum(changed>0),0),
          coalesce(sum(changed),0),coalesce(sum(wrong>0),0),
          coalesce(sum(wrong),0),coalesce(sum(changed>0 AND changed<n),0)
          FROM cohorts
        """).fetchone()
        return dict(
            zip(
                ("groups", "items", "touched", "changes", "split", "wrong", "partial"),
                summary,
                strict=True,
            )
        )
    finally:
        db.close()


def products(rows):
    seen = set()
    for raw_sku, group in groupby(rows, key=lambda r: r[1]):
        sku = int(raw_sku)
        require(sku not in seen)
        seen.add(sku)
        yield sku, patrol.parse(group)


def panel(rows, run):
    lo, hi = map(day_number, patrol.WINDOWS[int(run)])
    buckets, drops, audit, moves, direct = collect(products(rows), lo, hi)
    return {
        "audit": audit,
        "moves": moves,
        "direct": direct,
        "drops": [
            [five, free, list(trace), n]
            for (five, free, trace), n in sorted(drops.items())
        ],
        "scopes": tabulate(buckets),
        "sql": crosscheck(buckets),
    }


def source(path):
    with gzip.open(path, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    panels = {}
    with gzip.open(path, "rb") as f:
        rows = (line.rstrip(b"\n").split(b"\t") for line in f)
        for key, stream in groupby(rows, key=lambda row: row[0]):
            run = key.decode()
            if run == "#":
                for fields in stream:
                    require(fields[0] == b"#" and int(fields[-1]) == 0)
                continue
            require(run in ("1", "2") and run not in panels)
            panels[run] = panel(stream, run)
    return {"daily_sha256": digest, "panels": panels}


def summarize(data, scope):
    total = Counter()
    scale = defaultdict(Counter)
    multi = Counter()
    seen = set()
    for entry in data["histogram"]:
        require(len(entry) == 7 and all(type(v) is int and v >= 0 for v in entry))
        n, down, up, free, five, wrong, freq = entry
        changed = down + up
        require(
            n > 0
            and freq > 0
            and wrong < n
            and changed <= n
            and max(free, five) <= down
        )
        require(tuple(entry[:-1]) not in seen)
        seen.add(tuple(entry[:-1]))
        if scope != "seller":
            require(wrong <= changed and (wrong or changed in (0, n)))
            require(not (not wrong and up and down))
            if scope.startswith("same_price") and 0 < five < n:
                require(min(five, n - five) <= wrong)
        for k, v in (
            ("items", n),
            ("lower", down),
            ("higher", up),
            ("free", free),
            ("five", five),
        ):
            total[k] += freq * v
        label = next(
            name
            for maximum, name in (
                (1, "1"),
                (4, "2-4"),
                (9, "5-9"),
                (19, "10-19"),
                (49, "20-49"),
                (n, "50+"),
            )
            if n <= maximum
        )
        band = scale[label]
        band["groups"] += freq
        band["items"] += n * freq
        if changed:
            band["touched"] += freq
            band["refresh"] += n * freq
            band["changes"] += changed * freq
            band["wrong"] += wrong * freq
            band["records"] += min(changed, 1 + wrong) * freq
        if n == 1:
            total["singletons"] += freq
            total["single_changes"] += freq * changed
            continue
        multi["groups"] += freq
        multi["items"] += n * freq
        if not changed:
            continue
        multi["touched"] += freq
        multi["recheck_all"] += n * freq
        multi["changes"] += changed * freq
        multi["down"] += down * freq
        multi["up"] += up * freq
        multi["free"] += free * freq
        multi["five"] += five * freq
        multi["partial"] += (changed < n) * freq
        multi["split"] += bool(wrong) * freq
        multi["partial_split"] += bool(wrong and changed < n) * freq
        multi["wrong"] += wrong * freq
        multi["uniform_or_item_records"] += min(changed, 1 + wrong) * freq
        multi["opposite_moves"] += bool(up and down) * freq
        multi["mixed_hits"] += (0 < five < n) * freq
        if scope.startswith("same_price"):
            multi["min_threshold_errors"] += min(five, n - five) * freq
    require(multi["items"] + total["singletons"] == total["items"])
    require(
        multi["changes"] + total["single_changes"] == total["lower"] + total["higher"]
    )
    require(0 <= data["split_sellers"] <= data["changed_sellers"] <= multi["touched"])
    require(0 <= data["most_splits_one_seller"] <= multi["split"])
    require(bool(data["split_products"]) == bool(multi["split"]))
    require(data["split_products"] <= multi["recheck_all"])
    total["recheck_all"] = multi["recheck_all"] + total["single_changes"]
    total["item_records"] = multi["changes"] + total["single_changes"]
    total["uniform_or_item_records"] = (
        multi["uniform_or_item_records"] + total["single_changes"]
    )
    require(sum(b["changes"] for b in scale.values()) == total["item_records"])
    require(sum(b["refresh"] for b in scale.values()) == total["recheck_all"])
    require(
        sum(b["records"] for b in scale.values()) == total["uniform_or_item_records"]
    )
    return {
        "scale": scale,
        "total": total,
        "multi": multi,
        **{k: v for k, v in data.items() if k != "histogram"},
    }


def persistence(records):
    cohorts = {}
    for group in ("all", "five", "free"):
        ages = {str(day): Counter() for day in DAYS}
        n = 0
        for five, free, trace, count in records:
            require(type(five) is bool and type(free) is bool)
            require(type(count) is int and count > 0 and set(trace) <= OUTCOMES)
            if (group == "five" and not five) or (group == "free" and not free):
                continue
            n += count
            for age, status in zip(DAYS, trace, strict=True):
                ages[str(age)][status] += count
        if group == "five":
            observed = {
                day: row["same"] + row["different_five"] for day, row in ages.items()
            }
        elif group == "free":
            observed = {day: row["same"] for day, row in ages.items()}
        else:
            observed = {
                day: row["same"] + row["different_five"] + row["different_lower"]
                for day, row in ages.items()
            }
        cohorts[group] = {"n": n, "days": ages, "still_qualifies": observed}
    return cohorts


def confusion(moves, scope, target):
    stats = Counter()
    for flags, price, fee, estimate, actual, count in moves:
        require(flags in ("fixed", "different") and count > 0)
        if scope != "all" and flags != scope:
            continue
        require(price in ("up", "down", "flat") and fee in ("up", "down", "flat"))
        require(estimate in (0, *TARGETS) and actual in (0, *TARGETS))
        require(not estimate or price == "down")
        require(estimate == actual or fee == ("down" if actual > estimate else "up"))
        now, stale = actual >= target, estimate >= target
        stats["pairs"] += count
        stats["qualifying"] += count * now
        stats["candidates"] += count * stale
        if now:
            stats["price_" + price] += count
            if fee == "flat":
                stats["unit_only"] += count
            elif price == "flat":
                stats["fee_only"] += count
            else:
                stats["both_changed"] += count
            if not stale:
                stats["missed_" + price] += count
        outcome = (
            ("both" if stale else "missed")
            if now
            else ("false_candidates" if stale else "neither")
        )
        stats[outcome] += count
    require(
        stats["qualifying"]
        == stats["both"] + stats["missed"]
        == stats["unit_only"] + stats["fee_only"] + stats["both_changed"]
    )
    require(stats["fee_only"] == stats["missed_flat"])
    require(
        stats["missed"] == sum(stats["missed_" + k] for k in ("up", "down", "flat"))
    )
    return stats


def thresholds(data, edges, followup):
    moves = data["moves"]
    out = {}
    for target in TARGETS:
        fixed = confusion(moves, "fixed", target)
        extra = confusion(moves, "different", target)
        both = confusion(moves, "all", target)
        require(both == fixed + extra)
        require(fixed["pairs"] == edges["fixed"]["pairs"])
        require(extra["pairs"] == edges["different"]["pairs"])
        if target == 5:
            require(fixed["fee_only"] == followup["five"]["n"])
        for k in ("qualifying", "missed", "false_candidates"):
            require(fixed[k] == data["direct"][str(target)].get(k, 0))
        out[str(target)] = {"fixed": fixed, "different": extra, "all": both}
    return out


def analyze(data, previous):
    require(set(data["scopes"]) == set(SCOPES))
    scopes = {}
    original = previous["paper"]
    reference = original["edges"]["fixed"]
    require(data["audit"]["valid"] == original["sizes"]["valid"])
    require(data["audit"]["pairs"] == reference["pairs"])
    followup = persistence(data["drops"])
    for scope in SCOPES:
        report = summarize(data["scopes"][scope], scope)
        total = report["total"]
        require(total["items"] == reference["samePrice"])
        require(all(total[k] == reference[k] for k in ("lower", "higher", "free")))
        for k, label in (("lower", "all"), ("free", "free"), ("five", "five")):
            require(total[k] == followup[label]["n"])
        scopes[scope] = report
    baseline = scopes["prior_fee"]["multi"]
    require(
        len(data["sql"]) == 7 and all(baseline[k] == v for k, v in data["sql"].items())
    )
    require(scopes["seller"]["multi"]["items"] >= baseline["items"])
    for tighter, wider in (
        ("same_second", "five_minutes"),
        ("same_price_second", "same_second"),
        ("same_price_second", "same_price_half_hour"),
        ("five_minutes", "half_hour"),
        ("half_hour", "prior_fee"),
        ("same_price", "prior_fee"),
        ("same_price_half_hour", "same_price"),
        ("same_price_half_hour", "half_hour"),
    ):
        for field in ("items", "changes", "recheck_all", "wrong"):
            require(scopes[tighter]["multi"][field] <= scopes[wider]["multi"][field])
    return {
        "dates": previous["paperDates"],
        "scopes": scopes,
        "persistence": followup,
        "thresholds": thresholds(data, original["edges"], followup),
    }


def package(data):
    previous = patrol.verified()
    require(set(data["panels"]) == set(previous["panels"]))
    return {
        "plan_sha256": patrol.digest(PLAN),
        "archive_sha256": patrol.ZIP_SHA,
        "previous_sha256": patrol.PIN,
        "credit": patrol.CREDIT,
        "source": data,
        "results": {
            k: analyze(v, previous["panels"][k]) for k, v in data["panels"].items()
        },
    }


def verify():
    require(patrol.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(OUT.read_bytes() == canonical(package(doc["source"])))
    return doc


def replay(path, doc):
    require(canonical(package(source(path))) == canonical(doc))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--replay", type=Path, nargs="?", const=patrol.CACHE)
    options.add_argument("--archive", action="store_true")
    args = parser.parse_args()
    report = verify()
    if args.replay:
        replay(args.replay, report)
    if args.archive:
        WORK.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=WORK) as scratch:
            path = Path(scratch) / patrol.CACHE.name
            patrol.thin(path)
            replay(path, report)
    for run, row in report["results"].items():
        print(run, row["scopes"]["prior_fee"]["multi"])
