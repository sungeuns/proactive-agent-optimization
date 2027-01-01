"""Retail replay of dismissing a single opportunity. Only counts leave extraction."""

import csv
import json
import sys
from array import array
from collections import Counter, defaultdict
from hashlib import sha256

from . import catch_renew_dailywatch_malaysia as my
from . import catch_renew_feedresume_prior as old

ROOT = old.base.ROOT
OUT = ROOT / "results/catch-renew-watchtray-prior.json"
SOURCES = ROOT / "results/measured/catch-proof-retail.json"
SOURCE_SHA = "2dba9d71dde2ee502ff767d542fc6d21112e9ef4a0c3634ab1fafea9ab5097b4"
PIN = "a43f83ad7b0e35d3deaa756ce1b19b8855fcac24657f93e0263ad8e96a72c9b4"
DAY = 1440
COOL = (1, 3, 7, 14)
CAPS = (90, 98)
MODES = (
    "never",
    "every",
    "changes",
    "price",
    "fields",
    "lastPrice",
    "lastFields",
    "drop2",
    "endpoints",
    "withHistory",
    "includeOff",
    "change7",
    *(f"day{n}" for n in COOL),
)
MARKETS = ("colesDaily", "2026-02", "2026-12", *old.base.TYPES)
need = old.need


def inputs():
    content = SOURCES.read_bytes()
    need(sha256(content).hexdigest() == SOURCE_SHA)
    return {
        m: {k: entry[k] for k in ("url", "sha256", "rows", "daily")}
        for m, entry in json.loads(content)["data"].items()
    }


def spending():
    return {
        k: Counter(
            dict.fromkeys(
                ("hit", "late", "duplicate", "small", "afterOff", "afterGap"), 0
            )
        )
        for k in MODES
    }


def group(daily):
    return {
        f"{c}/{step}": {"events": Counter(), "arms": spending()}
        for c in CAPS
        for step in ((1, 3, 7) if daily else (1,))
    }


def replay(points, cap):
    """Signed prices map sale interruption to -1 and missing evidence to zero."""
    first = None
    key = None
    seq = []
    events = Counter()
    previous = points[0][1]
    observed = set()
    old_time = old_price = 0
    for i in range(1, len(points)):
        at, p, terms = points[i]
        if 0 < p <= cap:
            if previous > cap:
                key = i
                if first is None:
                    first = i
                else:
                    events["new"] += 1
                    events["priceSeen"] += p in observed
                    events["sameAsPrior"] += p == old_price
                    events["within1"] += at - old_time < DAY
                    events["within7"] += at - old_time < 7 * DAY
                old_time, old_price = at, p
                observed.add(p)
            elif previous <= 0:
                key = previous
                if first is not None:
                    events["off" if previous < 0 else "gap"] += 1
        else:
            key = None
        previous = p
        if first is not None:
            seq.append((i, at, p, terms, key))
    return seq, events


def score(seq, cap, step, out, events):
    """Counts exclude the common first alert and every read before it."""
    sums = out["events"]
    sums.update(events)
    sums["registeredDrop"] += 1
    sums["repeatItems"] += events["new"] > 0
    sums["maxNew"] = max(sums["maxNew"], events["new"])
    i0, t0, p0, q0, _ = seq[0]
    prices = {p0}
    fields = {(p0, q0)}
    prior = {k: (t0, p0, q0, i0) for k in MODES}
    seen = {i0}
    last_price, last_terms = p0, q0
    for i, at, p, q, e in seq[step::step]:
        sums["reads"] += 1
        change = (p, q) != (last_price, last_terms)
        across = last_price > cap
        boundary = last_price
        if step > 1:
            for j in range(i - i0 - 1, i - i0 - step, -1):
                v = seq[j][2]
                if not 0 < v <= cap:
                    boundary = v
                    break
        last_price, last_terms = p, q
        if not 0 < p <= cap:
            continue
        sums["readyReads"] += 1
        if e > 0 and e not in seen:
            sums["possible"] += 1
            sums["onset"] += e == i
            seen.add(e)
        new = boundary > cap
        rules = {
            "every": True,
            "changes": change,
            "price": p not in prices,
            "fields": (p, q) not in fields,
            "lastPrice": p != prior["lastPrice"][1],
            "lastFields": (p, q) != prior["lastFields"][1:3],
            "drop2": p * 100 <= 98 * prior["drop2"][1],
            "endpoints": across,
            "withHistory": new,
            "includeOff": new or boundary < 0,
            "change7": change and at - prior["change7"][0] >= 7 * DAY,
        }
        for n in COOL:
            rules[f"day{n}"] = at - prior[f"day{n}"][0] >= n * DAY
        for k, send in rules.items():
            if not send:
                continue
            z = out["arms"][k]
            _, before, _, oldkey = prior[k]
            if e <= 0:
                z["afterOff" if e < 0 else "afterGap"] += 1
            elif oldkey == e:
                z["duplicate"] += 1
                z["small"] += 0 < abs(p - before) * 100 <= before * 2
            else:
                z["hit"] += 1
                z["late"] += i != e
            prior[k] = (at, p, q, e)
        prices.add(p)
        fields.add((p, q))


def examine(points, out, daily=True):
    start = next((p for _, p, _ in points if p > 0), None)
    if not start:
        return
    for ratio in CAPS:
        cap = start * ratio // 100
        seq, events = replay(points, cap)
        for pace in (1, 3, 7) if daily else (1,):
            block = out[f"{ratio}/{pace}"]
            z = block["events"]
            z["items"] += 1
            if seq:
                score(seq, cap, pace, block, events)


def daily_series(name):
    """Local, anonymous day order. Yields paths of (minute, signed price, terms)."""
    if name == "colesDaily":
        for seq in old.coles_series().values():
            yield [
                (i * DAY, -1 if x == old.OFF else x.price, x.terms)
                for i, x in enumerate(seq)
            ]
        return
    need(name in ("2026-02", "2026-12"))
    month = name
    meta = inputs()[month]
    path = ROOT / "artifacts/prices-grocery" / ("pricecatcher_" + month + ".csv")
    need(sha256(path.read_bytes()).hexdigest() == meta["sha256"])
    amounts = {}
    days = [0] * 28
    cache = {}
    with path.open("rb") as source:
        need(next(source).strip() == b"date,premise_code,item_code,price")
        for line in source:
            day, shop, item, price = line.strip().split(b",")
            slot = int(day[-2:]) - 1
            need(day[:7] == month.encode() and 0 <= slot < 28)
            days[slot] += 1
            key = (int(shop), int(item))
            if min(key) <= 0:
                continue
            if price not in cache:
                cache[price] = my.sen(price)
            if key not in amounts:
                amounts[key] = array("i", [0]) * 28
            my.update(amounts[key], slot, cache[price])
    need(days == meta["daily"] and sum(days) == meta["rows"])
    for series in amounts.values():
        yield [(i * DAY, max(v, 0), ()) for i, v in enumerate(series)]


def fuel():
    base = old.base
    cross = base.archive.cross
    series = defaultdict(list)
    out = {k: group(False) for k in base.TYPES}
    for i, meta in enumerate(cross.qld.sources()["files"], 1):
        path = ROOT / "artifacts/cross-market" / cross.qld.path(i).name
        need(sha256(path.read_bytes()).hexdigest() == meta["sha256"])
        with path.open(encoding="utf-8-sig", newline="") as src:
            for row in csv.DictReader(src):
                series[row["Fuel_Type"], int(row["SiteId"])].append(
                    (cross.minute(row["TransactionDateutc"]), int(row["Price"]))
                )
    audit = {k: base.gas_book()["audit"] for k in out}
    for (kind, _), records in series.items():
        k = kind if kind in base.TYPES[:2] else "Other"
        points = [
            (t, 0 if v is None else -1 if v == 0 else v, ())
            for t, v in base.archive.timeline(records, audit[k])
        ]
        examine(points, out[k], False)
    for k, z in base.read()["fuel"]["groups"].items():
        need(z["audit"] == audit[k])
    return out


def capture():
    meta = inputs()
    outputs = {}
    for name in ("colesDaily", *meta):
        outputs[name] = group(True)
        for points in daily_series(name):
            examine(points, outputs[name])
        print(name, file=sys.stderr, flush=True)
    outputs.update(fuel())
    return {
        "groups": outputs,
        "previous": old.PIN,
        "prices": meta,
        "credit": [
            "Coles via libre.net.au (CC0)",
            "KPDN and DOSM Malaysia PriceCatcher (CC BY 4.0)",
            "State of Queensland 2025 fuel price reports (CC BY 4.0)",
            "Anonymous counts of simulated dismissals and re-alerts. Noncommercial research.",
        ],
    }


def validate(data):
    need(
        data["previous"] == old.PIN
        and data["prices"] == inputs()
        and set(data["groups"]) == set(MARKETS)
    )
    original = old.summary(old.frozen())
    for name, groups in data["groups"].items():
        need(groups.keys() == group(name not in old.base.TYPES).keys())
        for tag, block in groups.items():
            head, stride = tag.split("/")
            z = Counter(block["events"])
            arms = block["arms"]
            need(set(arms) == set(MODES))
            need(z["items"] >= z["registeredDrop"] >= z["repeatItems"])
            need(z["new"] >= z["possible"] >= z["onset"])
            need(z["new"] >= z["priceSeen"] >= z["sameAsPrior"])
            need(z["new"] >= z["within7"] >= z["within1"])
            if stride == "1":
                need(z["new"] == z["possible"] == z["onset"])
                need(arms["withHistory"] == arms["endpoints"])
                if name in original:
                    need(
                        z["registeredDrop"]
                        == original[name][head + "_first"][0]["total"]
                    )
                    need(z["new"] == original[name][head + "_more"][0]["total"])
            for k, a in arms.items():
                need(
                    set(a) == set(arms["every"])
                    and all(type(n) is int and n >= 0 for n in a.values())
                )
                need(z["possible"] >= a["hit"] >= a["late"])
                need(a["duplicate"] >= a["small"])
                shown = a["hit"] + a["duplicate"] + a["afterGap"] + a["afterOff"]
                need(shown <= z["readyReads"] <= z["reads"])
                if k == "every":
                    need(shown == z["readyReads"])
                if k == "never":
                    need(not shown)
                if k == "withHistory":
                    need(
                        a["hit"] == z["possible"] == shown
                        and a["late"] == z["possible"] - z["onset"]
                    )
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return validate(json.loads(raw))


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    doc = frozen()
    if sys.argv[1:]:
        need(capture() == doc)
    for name in MARKETS:
        group90 = doc["groups"][name]["90/1"]
        z = Counter(group90["events"])
        print(
            name,
            z["registeredDrop"],
            z["new"],
            {
                k: [a["hit"], a["duplicate"], a["afterOff"] + a["afterGap"]]
                for k, a in group90["arms"].items()
                if k in ("lastFields", "fields", "changes", "day7", "withHistory")
            },
        )


if __name__ == "__main__":
    main()
