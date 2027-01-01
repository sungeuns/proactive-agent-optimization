"""Measure Carry publication sizes, fallback, and a shared two-read budget offline."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from tools.sale_times import require, unique

from . import aisle_http as http
from . import aisle_panel as aisle

OUT = http.OUT.with_name("wake-cost.json")
PIN = "55ddf2d73206c9cbcc0020da1f0ac07b62e02678888e4f732c99dde4573c37bd"
PRIMARY = "fb23c8e96197c38bf83fcb17a8f4c08d637128ee39e701915a9ca62c9975a953"
WIDTHS = (1, 2, 4, 8, 16)
PARTS = (1, 4, 16, 64, 256)
MODES = ("group", "below", "once", "refresh")
LIMIT = 3072
DAYS = range(1, 15)
SLOTS = (5, 10)


def group(sku, parts):
    require(parts in PARTS)
    return aisle.fnv(sku) >> (33 - parts.bit_length())


def choose(traces):
    return next(
        (
            n
            for n in PARTS
            if traces[str(n)]["maxBytes"] <= LIMIT and traces[str(n)]["minCount"] >= 5
        ),
        None,
    )


def acquisition(month):
    catalog, days, _ = http.panel.load(month)
    ids, devices = http.cohort(catalog, days)
    labels = [[ids[k] for k in keys] for keys in devices]
    require(len({id for keys in labels for id in keys}) == 128)
    tables = [
        {ids[k]: value for k, value in day.items() if k in ids} for day in days[15:30]
    ]
    return tables, labels


def oracle(tables, parts, month=http.MONTH):
    """Independent construction of same-day eligible rows, including price gaps."""
    start = int(datetime.fromisoformat(month + "-15").replace(tzinfo=UTC).timestamp())
    registered = tables[0]
    last = registered.copy()
    high = registered.copy()
    seen = set()
    locations = {id: group(id, parts) for table in tables for id in table}
    for day, prices in enumerate(tables[1:], 1):
        changed = {id for id, p in prices.items() if p < last.get(id, 0)}
        below = {id for id, p in prices.items() if p < high.get(id, 0)}
        first = {id for id, p in prices.items() if p < registered.get(id, 0)} - seen
        require(first <= changed <= below)
        records = {}
        for mode, selected in (
            ("group", prices),
            ("below", below),
            ("once", first),
            ("refresh", []),
        ):
            buckets = {
                locations[id]: [] for id in (first if mode == "once" else changed)
            }
            for id in sorted(selected):
                key = locations[id]
                if key in buckets:
                    buckets[key].append([id, aisle.price(prices[id])])
            output = {}
            time = start + day * 86400
            for index, rows in buckets.items():
                prefix = [
                    1,
                    "market",
                    "MY",
                    "MYR",
                    "one",
                    time,
                    time,
                    time + 86400,
                    parts,
                    index,
                ]
                size = len(aisle.pack(["carry-1", mode, [*prefix, rows]]))
                kind = mode
                if size > LIMIT:
                    kind = "refresh"
                    rows = []
                    size = len(aisle.pack(["carry-1", kind, [*prefix, rows]]))
                output[index] = (kind, size, [id for id, _ in rows])
            records[mode] = output
        yield records
        last.update(prices)
        for id, p in prices.items():
            high[id] = max(p, high.get(id, 0))
        seen.update(first)


def wire(tables, parts, month):
    rows = [[[k, aisle.price(v)] for k, v in sorted(table.items())] for table in tables]
    result = subprocess.run(
        ["node", str(Path(__file__).with_suffix(".cjs"))],
        input=json.dumps({"rows": rows, "parts": parts, "month": month}).encode(),
        stdout=subprocess.PIPE,
        check=True,
        timeout=180,
    )
    data = json.loads(result.stdout, object_pairs_hook=unique)
    days = data["days"]
    require(data["limit"] == LIMIT and len(days) == 15)
    for day, expected in zip(days[1:], oracle(tables, parts, month), strict=True):
        for mode, check in expected.items():
            packets = day["issued"][mode]
            require(len(packets) == len(check))
            require({i: (k, n, ids) for i, k, n, z, ids in packets} == check)
            day["issued"][mode] = {
                i: (kind, raw, compressed, set(ids))
                for i, kind, raw, compressed, ids in packets
            }
    return days


def opportunities(tables, items):
    first, active, eligible = {}, set(), [set()]
    for d in DAYS:
        lower = {
            id for id in items if id in tables[d] and tables[d][id] < tables[0][id]
        }
        active.intersection_update(lower)
        for id in lower - first.keys():
            active.add(id)
            first[id] = d
        eligible.append(active.copy())
    return first, eligible


def replay(tables, days, parts, items, mode, lag=0):
    """One read captures all of today's prices, regardless of how many alerts ask for it."""
    stats = Counter(
        dict.fromkeys(
            (
                "sent",
                "fallback",
                "raw",
                "gzip",
                "reads",
                "fixed",
                "packed",
                "requests",
                "blocks",
                "refused",
                "eligible",
                "first",
                "episode",
                "ever",
            ),
            0,
        )
    )
    topics = {id: group(id, parts) for id in items}
    subscriptions = set(topics.values())
    pending = set(items)
    first, active = opportunities(tables, items)
    stats["eligible"] = len(first)
    last = 0
    calendar = mode in ("fixed", "daily")
    for day in DAYS:
        if not calendar:
            for i in subscriptions & days[day]["issued"][mode].keys():
                kind, raw, gzip, _ = days[day]["issued"][mode][i]
                stats["sent"] += 1
                stats["raw"] += raw
                stats["gzip"] += gzip
                stats["fallback"] += kind == "refresh" and mode != "refresh"
        need = mode == "daily" or (mode == "fixed" and day in SLOTS)
        arrived = day - lag
        detected = set()
        if not calendar and arrived > last:
            inbox = days[arrived]["issued"][mode]
            for i in subscriptions & inbox.keys():
                kind, _, _, ids = inbox[i]
                if kind == "refresh":
                    need |= any(topics[id] == i for id in pending)
                else:
                    offered = {
                        id
                        for id in pending & ids
                        if tables[arrived][id] < tables[0][id]
                    }
                    if lag:
                        need |= bool(offered)
                    else:
                        detected |= offered
        if need and mode != "daily" and stats["reads"] >= 2:
            stats["refused"] += 1
        elif need:
            stats["reads"] += 1
            stats["fixed"] += days[day]["raw"]
            stats["packed"] += days[day]["gzip"]
            stats["requests"] += len(subscriptions)
            stats["blocks"] += sum(days[day]["blocks"][i] for i in subscriptions)
            last = day
            detected = {
                id
                for id in pending
                if id in tables[day] and tables[day][id] < tables[0][id]
            }
        pending -= detected
        stats["first"] += sum(first[id] == day for id in detected)
        stats["episode"] += len(active[day] & detected)
        stats["ever"] += len(detected)
    return stats


def evaluate(tables, sets, parts, days):
    counts = Counter(group(id, parts) for id in tables[0])
    result = {
        "maxBytes": max(days[0]["capacity"]),
        "minCount": min(counts[i] for i in range(parts)),
        "published": {},
        "devices": {},
    }
    for mode in MODES:
        rows = [v for d in DAYS for v in days[d]["issued"][mode].values()]
        result["published"][mode] = {
            "sent": len(rows),
            "fallback": sum(k == "refresh" and mode != "refresh" for k, *_ in rows),
            "raw": sum(r for _, r, _, _ in rows),
            "gzip": sum(z for _, _, z, _ in rows),
        }
    for n in WIDTHS:
        devices = [ids[i : i + n] for ids in sets for i in range(0, 16, n)]
        subscriptions = [i for ids in devices for i in {group(id, parts) for id in ids}]
        score = {
            "subscriptions": len(subscriptions),
            "minCandidates": min(counts[i] for i in subscriptions),
            "small": sum(counts[i] < 5 for i in subscriptions),
            "plans": {},
        }
        for mode in ("daily", "fixed", *MODES):
            for lag in (0, 1) if mode in MODES else (0,):
                values = Counter()
                for items in devices:
                    values.update(replay(tables, days, parts, items, mode, lag))
                score["plans"][mode + ("Late" if lag else "")] = values
        result["devices"][str(n)] = score
    return result


def build(month):
    tables, sets = acquisition(month)
    traces = {}
    for n in PARTS:
        days = wire(tables, n, month)
        traces[str(n)] = evaluate(tables, sets, n, days)
        print(
            month, n, traces[str(n)]["minCount"], traces[str(n)]["maxBytes"], flush=True
        )
        if n in (1, 256) and month == http.MONTH:
            ref = http.check()["discovery"]
            channel = "all" if n == 1 else "block"
            require(
                sum(days[d]["blocks"][group(ids[0], n)] for d in DAYS for ids in sets)
                == ref[channel]["body"]
            )
    return {
        "source": http.panel.prior.PINS[month],
        "month": month,
        "limit": LIMIT,
        "selected": choose(traces),
        "parts": traces,
    }


def capture():
    return {month: build(month) for month in http.panel.prior.PINS}


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def verify(data):
    require(set(data) == set(http.panel.prior.PINS))
    baseline = json.loads(encode(data[http.MONTH]), object_pairs_hook=unique)
    for trace in baseline["parts"].values():
        for width in (2, 4, 8):
            trace["devices"].pop(str(width))
    require(hashlib.sha256(encode(baseline)).hexdigest() == PRIMARY)
    for month, study in data.items():
        require(
            study["source"] == http.panel.prior.PINS[month] and study["month"] == month
        )
        require(study["limit"] == LIMIT)
        records = study["parts"]
        require(set(records) == set(map(str, PARTS)))
        require(study["selected"] == choose(records))
        full = records["1"]["devices"]["1"]["plans"]
        for n in PARTS:
            trace = records[str(n)]
            require(trace["maxBytes"] > 0 and trace["minCount"] >= 0)
            published = trace["published"]
            require(set(published) == set(MODES))
            require(
                0 <= published["once"]["sent"] <= published["group"]["sent"] <= n * 14
            )
            require(
                published["refresh"]["sent"]
                == published["below"]["sent"]
                == published["group"]["sent"]
            )
            require(published["refresh"]["fallback"] == 0)
            for stats in published.values():
                require(
                    0 <= stats["fallback"] <= stats["sent"]
                    and 0 < stats["raw"] <= LIMIT * stats["sent"]
                )
            require(set(trace["devices"]) == set(map(str, WIDTHS)))
            previous = 129
            for width in WIDTHS:
                group = trace["devices"][str(width)]
                devices = 128 // width
                count = group["subscriptions"]
                require(devices <= count <= min(n * devices, previous))
                previous = count
                require(group["minCandidates"] >= max(trace["minCount"], 1))
                require(
                    0 <= group["small"] <= count
                    and (group["small"] > 0) == (group["minCandidates"] < 5)
                )
                plans = group["plans"]
                require(
                    set(plans)
                    == {"daily", "fixed", *MODES, *(mode + "Late" for mode in MODES)}
                )
                for mode, score in plans.items():
                    require(all(type(v) is int and v >= 0 for v in score.values()))
                    require(score["eligible"] == full["daily"]["eligible"] <= 128)
                    require(
                        score["first"]
                        <= score["episode"]
                        <= score["ever"]
                        <= score["eligible"]
                    )
                    require(score["reads"] <= score["requests"] <= 14 * count)
                    require(score["requests"] <= score["reads"] * min(n, width))
                    require(score["fallback"] <= score["sent"] <= 14 * count)
                    require(score["raw"] <= LIMIT * score["sent"])
                    require(
                        (score["reads"] == 0)
                        == (score["fixed"] == score["packed"] == score["blocks"] == 0)
                    )
                    if mode in ("daily", "fixed"):
                        slots = 14 if mode == "daily" else 2
                        require(
                            score["reads"] == devices * slots
                            and score["requests"] == count * slots
                        )
                        require(score["sent"] == score["refused"] == 0)
                        require(
                            all(
                                score[k] == full[mode][k]
                                for k in ("first", "episode", "ever")
                            )
                        )
                        require(
                            score["packed"] * width
                            == trace["devices"]["1"]["plans"][mode]["packed"]
                        )
                        if mode == "daily":
                            require(score["first"] == score["eligible"])
                    else:
                        require(score["reads"] <= devices * 2)
                        base = mode.removesuffix("Late")
                        require(
                            all(
                                score[k] == plans[base][k]
                                for k in ("raw", "gzip", "sent", "fallback")
                            )
                        )
                        if not score["fallback"] and base != "refresh":
                            if mode == base:
                                require(
                                    score["first"] == score["eligible"]
                                    and not score["reads"]
                                )
                            elif width == 1:
                                require(score["first"] == 0)
    return data


def check():
    payload = OUT.read_bytes()
    require(hashlib.sha256(payload).hexdigest() == PIN)
    return verify(json.loads(payload, object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--record", action="store_true")
    flags.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.record:
        data = verify(capture())
        OUT.write_bytes(encode(data))
    else:
        data = check()
        if args.replay:
            require(encode(capture()) == OUT.read_bytes())
    print(
        "Wake cost",
        hashlib.sha256(OUT.read_bytes()).hexdigest(),
        {k: v["selected"] for k, v in data.items()},
    )


if __name__ == "__main__":
    main()
