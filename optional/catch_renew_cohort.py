"""Per-time, per-host packing study over a frozen public catalogue. No requests are sent."""

import argparse
import gzip
import json
import random
import zlib

from . import catch_renew_signal_cost as cost

p, cal, h, check, encode = cost.p, cost.cal, cost.h, cost.check, cost.encode
PLAN = cal.PLAN.with_name("catch-renew-cohort-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-cohort.json")
PIN = "43468a420d11485effcf15165f5e8f380be00148742fe5451c21847c9a7c1c20"
RESULT = "2d2cd6f6733562545ac886ae2923ac80e5c4c6ef106aa60073269ba659e776c8"
WATCH = (4, 16, 64, 256)
HOSTS = (1, 4, 16, 64)
WAIT = (1, 2, 4, 7, 14)
PERIOD = (7, 14)
METHODS = ("periodic", *(str(k) for k in WAIT))
FIELDS = (
    "calls",
    "items",
    "request",
    "raw",
    "gzip",
    "single",
    "small",
    "medium",
    "large",
    "full",
)
GRADES = ("hit", "same_hit", "partial", "stale", "merged", "panel", "gap", "wait")
EXPOSURE = ("watches", "eligible", "same", "partial", "signals", "visits", "gaps")
STRIDE = 100
OVERHEAD = 512


def compact(value):
    return json.dumps(value, separators=(",", ":")).encode("ascii")


def lists(keys, name):
    keys = sorted(keys)
    return [
        random.Random(f"OfferWatch/259/{name}/{agent}").sample(keys, max(WATCH))
        for agent in range(max(HOSTS))
    ]


def wire(rows):
    """Compress the response separately for each physical call."""
    values = [0] * len(FIELDS)
    for i in range(0, len(rows), STRIDE):
        packet = rows[i : i + STRIDE]
        n = len(packet)
        request = b"[" + b",".join(r[0] for r in packet) + b"]"
        raw = b"[" + b",".join(r[1] for r in packet) + b"]"
        packed = gzip.compress(raw, compresslevel=6, mtime=0)
        values[0] += 1
        values[1] += n
        values[2] += len(request)
        values[3] += len(raw)
        values[4] += len(packed)
        values[
            5 if n == 1 else 6 if n <= 8 else 7 if n <= 32 else 8 if n < STRIDE else 9
        ] += 1
    return values


def cells(key, path, stamps, slots):
    """Prepare private replay rows and score decisions without disclosing identifiers."""
    start, values, events = path
    stats = dict.fromkeys(p.prior.STATS, 0)
    latest, episode, eligible, same = p.prior.reference(values, stats)
    end = len(latest)
    check(len(events) == len(eligible) + stats["gap_eligible"] + stats["end_eligible"])
    check(len(set(events)) == len(events))
    result = {
        "counts": dict(
            zip(
                EXPOSURE,
                (
                    1,
                    len(eligible),
                    len(same),
                    len(events) - len(eligible),
                    len(events),
                    end - 1,
                    stats["gap"],
                ),
                strict=True,
            )
        )
    }
    sku = str(key // 8)
    requested = compact(sku)
    tags = set(events)
    last = -100
    for i in range(1, end):
        if i in tags:
            last = i
        v = values[i]
        row = [sku, abs(v), v > 0]
        if latest[i]:
            row.extend((stamps[start + latest[i]], -values[latest[i]]))
        slots[start + i][key] = (requested, compact(row), i - last)
    for k in PERIOD:
        hit = same_hit = partial = 0
        observed = set()
        for i, tag in enumerate(episode):
            if not tag or not latest[i] or values[i] >= -values[latest[i]]:
                continue
            if (tag, i % k) not in observed:
                observed.add((tag, i % k))
                if tag < 0:
                    partial += 1
                else:
                    hit += 1
                    same_hit += tag in same
        result["p" + str(k)] = {"hit": hit, "same_hit": same_hit, "partial": partial}
    for k in WAIT:
        row = dict.fromkeys(GRADES, 0)
        # Across all residues, every possible boundary occurs once. No final flush.
        for n, i in enumerate(events):
            tag = episode[i]
            check(tag and latest[i] and values[i] < -values[latest[i]])
            for j in range(i, i + k):
                if j >= end:
                    outcome = "gap" if end < len(values) else "panel"
                elif n + 1 < len(events) and events[n + 1] <= j:
                    outcome = "merged"
                else:
                    row["wait"] += j - i
                    if latest[i] != latest[j] or values[j] >= -values[latest[i]]:
                        outcome = "stale"
                    elif tag < 0:
                        outcome = "partial"
                    else:
                        outcome = "hit"
                        row["same_hit"] += tag in same
                row[outcome] += 1
        result["e" + str(k)] = row
    return result


def physical(slots, groups):
    """All offsets combined, by exact plate. Do not charge a SKU twice in one group."""
    totals = {name: [0] * len(FIELDS) for name in METHODS}
    for members in groups:
        for slot in slots:
            live = sorted(slot.keys() & members)
            if not live:
                continue
            selected = [slot[key] for key in live]
            for field, n in enumerate(wire(selected)):
                totals["periodic"][field] += n
            due = [r for r in selected if r[2] < max(WAIT)]
            if not due:
                continue
            prev = -1
            for k in WAIT:
                rows = [r for r in due if r[2] < k]
                if not rows:
                    continue
                # Reuse serialization when adjacent policies have the very same rows.
                if len(rows) != prev:
                    packed = wire(rows)
                    prev = len(rows)
                target = totals[str(k)]
                for field, n in enumerate(packed):
                    target[field] += n
    return {
        name: dict(zip(FIELDS, values, strict=True)) for name, values in totals.items()
    }


def cohorts(paths, stamps, name):
    baskets = lists(paths, name)
    slots = [{} for _ in stamps]
    grades = {
        key: cells(key, paths[key], stamps, slots) for key in set().union(*baskets)
    }
    records = {}
    for n in WATCH:
        members = [set(row[:n]) for row in baskets]
        result = {
            "grade": cal.combine([grades[key] for basket in members for key in basket]),
            "hosts": {},
        }
        for size in HOSTS:
            groups = [
                set().union(*members[i : i + size])
                for i in range(0, len(members), size)
            ]
            result["hosts"][str(size)] = physical(slots, groups)
        records[str(n)] = result
    return records


def extract(name, lab):
    paths, audit, totals, stamps = p.load(lab)
    regions = {}
    for i, cc in enumerate(cal.MARKETS):
        group = {k: v for k, v in paths.items() if k % 8 == i}
        regions[cc] = {
            "signals": totals[i],
            "lists": cohorts(group, stamps, name + "/" + cc),
        }
    return {"audit": audit, "regions": regions}


def replay():
    check(cal.digest(PLAN) == PIN)
    return {
        "plan": PIN,
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "panels": {name: extract(name, lab) for name, lab in h.PANEL.items()},
    }


def validate_wire(row):
    p.prior.counts(row, FIELDS, 10**11)
    calls = row["calls"]
    check(calls == sum(row[name] for name in FIELDS[5:]))
    lower = tuple(zip(FIELDS[5:], (1, 2, 9, 33, 100), strict=True))
    upper = tuple(zip(FIELDS[5:], (1, 8, 32, 99, 100), strict=True))
    check(
        sum(row[name] * n for name, n in lower)
        <= row["items"]
        <= sum(row[name] * n for name, n in upper)
    )
    check(row["items"] * 4 <= row["request"] <= row["items"] * 40)
    check(row["request"] + row["items"] * 6 <= row["raw"] <= row["items"] * 150)
    check(calls * 20 <= row["gzip"] <= row["raw"] + calls * 40)


def validate_list(row, width, count):
    check(type(row) is dict and set(row) == {"grade", "hosts"})
    check(set(row["hosts"]) == {str(n) for n in HOSTS})
    grade = row["grade"]
    check(
        set(grade) == {"counts", *(f"p{k}" for k in PERIOD), *(f"e{k}" for k in WAIT)}
    )
    total = grade["counts"]
    p.prior.counts(total, EXPOSURE, width * max(HOSTS) * count)
    check(total["watches"] == width * max(HOSTS))
    check(total["gaps"] <= total["watches"] and total["partial"] <= total["watches"])
    check(total["same"] <= total["eligible"] <= total["signals"] <= total["visits"])
    check(total["partial"] + total["eligible"] == total["signals"])
    previous = None
    for size in HOSTS:
        data = row["hosts"][str(size)]
        check(type(data) is dict and set(data) == set(METHODS))
        for key, packet in data.items():
            validate_wire(packet)
            check(packet["items"] <= data["periodic"]["items"])
            check(packet["items"] <= min(width * size, STRIDE) * packet["calls"])
            if previous:
                for item in ("items", "calls"):
                    check(packet[item] <= previous[key][item])
        previous = data
    alone = row["hosts"]["1"]
    check(alone["periodic"]["items"] == total["visits"])
    for mode, steps in (("e", WAIT), ("p", PERIOD)):
        for k in steps:
            scores = grade[mode + str(k)]
            p.prior.counts(
                scores,
                GRADES if mode == "e" else ("hit", "same_hit", "partial"),
                10**10,
            )
            check(scores["same_hit"] <= min(scores["hit"], k * total["same"]))
            check(
                scores["hit"] <= k * total["eligible"]
                and scores["partial"] <= k * total["partial"]
            )
            if mode == "e":
                charged = scores["hit"] + scores["partial"] + scores["stale"]
                check(charged == alone[str(k)]["items"])
                check(
                    charged + scores["panel"] + scores["gap"] + scores["merged"]
                    == k * total["signals"]
                )
                check(scores["wait"] <= (k - 1) * charged)
    check(
        grade["e1"]["hit"] == total["eligible"]
        and grade["e1"]["same_hit"] == total["same"]
    )
    check(grade["e1"]["partial"] == total["partial"])


def bill(packet):
    return packet["request"] + packet["gzip"] + OVERHEAD * packet["calls"]


def price(data, fee, size, key, share_checks=True):
    """Numerator of the expected price across one complete cycle of phase offsets."""
    period = int(key[1:])
    mode = "periodic" if key.startswith("p") else str(period)
    packet = data["hosts"][str(size if share_checks else 1)][mode]
    return bill(packet) + (
        period * fee * (max(HOSTS) // size) if mode != "periodic" else 0
    )


def offer(rows, width, size, key, share_checks):
    period = int(key[1:])
    mode = "periodic" if key.startswith("p") else str(period)
    count = len(rows) * max(HOSTS)
    entries = [(region["lists"][str(width)], fee) for region, fee in rows]
    packed = cal.combine(
        [entry["hosts"][str(size if share_checks else 1)][mode] for entry, _ in entries]
    )
    prices = [price(entry, fee, size, key, share_checks) for entry, fee in entries]
    wins = {
        str(k): sum(
            value * k <= period * price(entry, fee, size, f"p{k}", share_checks)
            for value, (entry, fee) in zip(prices, entries, strict=True)
        )
        for k in PERIOD
    }
    return {
        "bytes": sum(prices),
        "denominator": period * count,
        "wins": wins,
        "checks": packed,
    }


def report(doc):
    check(type(doc) is dict and set(doc) == {"plan", "zlib", "panels"})
    check(
        doc["plan"] == cal.digest(PLAN) == PIN
        and type(doc["zlib"]) is str
        and doc["zlib"]
    )
    check(doc["panels"].keys() == h.PANEL.keys())
    cost.verify()
    reference = json.loads(cost.FILE.read_bytes())["panels"]
    rows = []
    for name in h.PANEL:
        panel = doc["panels"][name]
        check(
            set(panel) == {"regions", "audit"}
            and encode(panel["audit"]) == encode(reference[name]["audit"])
        )
        check(set(panel["regions"]) == set(cal.MARKETS))
        for cc, region in panel["regions"].items():
            feed = reference[name]["feeds"][cc]
            check(
                set(region) == {"signals", "lists"}
                and type(region["signals"]) is int
                and region["signals"] == feed["signals"]
            )
            check(set(region["lists"]) == {str(k) for k in WATCH})
            for width in WATCH:
                validate_list(region["lists"][str(width)], width, feed["bodies"])
            rows.append((region, feed["gzip"] + OVERHEAD * feed["bodies"]))
    result = {}
    for width in WATCH:
        grade = cal.combine(
            [region["lists"][str(width)]["grade"] for region, _ in rows]
        )
        policies = [*(f"p{k}" for k in PERIOD), *(f"e{k}" for k in WAIT)]
        result[str(width)] = {"grade": grade}
        for name, sharing in (("pool", True), ("feed_only", False)):
            result[str(width)][name] = {
                str(size): {
                    key: offer(rows, width, size, key, sharing) for key in policies
                }
                for size in HOSTS
            }
    return result


def verify():
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    summary = verify()
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(summary, sort_keys=True))
