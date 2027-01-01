"""Calendar-day allocation of limited local price checks. No delivery model."""

import argparse
import json
import sys
from calendar import monthrange
from collections import Counter, defaultdict

from tools.sale_times import require, unique

from . import lantern_latch_pulse_pace_field as field

q = field.q
STEM = "lantern-latch-pulse-pace-calendar"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = q.BASE / f"{STEM}.json"
PLAN_SHA = "ea84c3a14394f222369970873daa82e77cdf96a1fc5c59fda55563040334e8b2"
PIN = "3482b1750da0a78fc08ce23a7816f2f5dc8ee4992a8b8a929da59d6c112b9183"
NEW = {
    "apr25": (
        "2025-04",
        "3d8f952038817acb6e575e595565c5ec91353ca9824b0438350fc387d533e69a",
    ),
    "apr26": (
        "2026-04",
        "fb7a8d9c4ed72e5d2f26cd3678178329f41ed104e9619c89a830210e08d61f19",
    ),
}
PANELS = NEW | field.NEW
CREDIT = field.CREDIT | {
    "sha256": dict(PANELS.values()),
    "changes": "Kept synchronized positive price sequences and their observed dates, simulated private caps and calendar-day read allocation. No user or notification data.",
}
CONTROLS = ("periodic", "trained", "range", "pool_range")
CALENDAR = {
    "calendar32": 32,
    "calendar128": 128,
    "global": None,
    "late": None,
    "lost": None,
    "retry": None,
    "correlated": None,
}
ARMS = (*CONTROLS, *CALENDAR)
METRICS = (*field.METRICS, "body_bytes", "with64")
TRAINED = (9, 15, 20, 25)


def groups(key):
    month, sha = PANELS[key]
    raw = field.field.d.daily(month, sha, monthrange(*map(int, month.split("-")))[1])
    support, paths = field.field.panel.cohorts(raw, 25)
    blocks = []
    buckets = defaultdict(list)
    # Keep seller and product order before the separate same-mask grouping.
    for (_, mask), rows in paths.items():
        days = tuple(t + 1 for t in range(support["ticks"]) if (mask >> t) & 1)
        require(len(days) == 25)
        for i in range(0, len(rows) - 9, 10):
            buckets[mask].append(len(blocks))
            blocks.append((days, [tuple(row) for row in rows[i : i + 10]]))
    packs = [
        ids[i : i + 32] for ids in buckets.values() for i in range(0, len(ids), 32)
    ]
    return (
        support
        | {
            "groups": len(blocks),
            "packs": len(packs),
            "days": len(buckets),
            "multi": sum(len(pack) for pack in packs if len(pack) > 1),
        },
        blocks,
        packs,
    )


def calendar_schedule(streams, mode):
    """Each stream contains only registration day and (day, bytes, hits) ticks."""
    width = CALENDAR[mode]
    copies = 2 if mode in ("retry", "correlated") else 1
    joins = defaultdict(list)
    observations = defaultdict(list)
    for i, (start, ticks) in enumerate(streams):
        joins[start].append(i)
        prev = start
        for t, (day, size, hits) in enumerate(ticks, 6):
            require(day > prev and size >= 0 and (size or not hits))
            observations[day].append((i, t, size, hits))
            prev = day
    rank, banks = {}, {}
    balances = Counter()
    sent = Counter()
    delayed = Counter()
    visits = [[] for _ in streams]
    counts = [Counter() for _ in streams]
    for day in sorted(joins.keys() | observations.keys()):
        for i in joins[day]:
            rank[i] = len(rank)
            banks[i] = rank[i] // width if width else 0
            balances[banks[i]] += 4
        queue = defaultdict(list)
        for i, t, size, hits in observations[day]:
            if size:
                sent[i] += 1
                counts[i]["signals"] += copies
                counts[i]["hint_bytes"] += copies * size
                if mode in ("lost", "retry", "correlated") and sent[i] % 10 == 0:
                    lost = 1 if mode == "retry" else copies
                    counts[i]["discarded"] += lost
                    if lost == copies:
                        hits = 0
            if mode == "late":
                counts[i]["discarded"] += int(t == 25 and bool(size))
                hits, delayed[i] = delayed[i], hits
            # At most one request per catalog and day even for two deliveries.
            if hits:
                queue[banks[i]].append((-hits, len(visits[i]), rank[i], i, t))
        for bank, requests in queue.items():
            for _, _, _, i, t in sorted(requests)[: balances[bank]]:
                visits[i].append(t)
                balances[bank] -= 1
            require(balances[bank] >= 0)
    require(sum(balances.values()) + sum(map(len, visits)) == 4 * len(streams))
    return visits, counts


def blank():
    return {name: dict.fromkeys(METRICS, 0) for name in ARMS}


def collect(total, row):
    for k, v in row.items():
        if k == "max_reads":
            total[k] = max(total[k], v)
        else:
            total[k] += v


def assess(support, blocks, packs):
    data = [None] * len(blocks)
    streams = [None] * len(blocks)
    control = {name: {} for name in CONTROLS}
    for pack in packs:
        packets, frames = [], []
        for i in pack:
            days, block = blocks[i]
            packet = field.wires(block)
            caps = tuple(row[0] * 95 // 100 for row in block)
            events, ticks = field.annotate(block, packet, caps)
            streams[i] = (
                days[4],
                [
                    (days[t - 1], len(packet[2]["range"][t]), ticks[t][2]["range"])
                    for t in range(6, 26)
                ],
            )
            data[i] = (block, caps, events, ticks)
            packets.append(packet)
            frames.append(ticks)
        for name in CONTROLS:
            rule, kind = field.ARMS[name]
            times = {"periodic": field.PERIODIC, "trained": TRAINED}.get(name, ())
            visits, counts = field.schedule(packets, frames, rule, kind, times)
            control[name].update(
                zip(pack, zip(visits, counts, strict=True), strict=True)
            )
    arms = blank()
    baseline = []
    for name in ARMS:
        if name in control:
            rows = (control[name][i] for i in range(len(blocks)))
        else:
            rows = zip(*calendar_schedule(streams, name), strict=True)
        for i, (when, counts) in enumerate(rows):
            found, row = field.noted(*data[i], when)
            if name == "periodic":
                baseline.append(found)
            row.update(counts)
            row["max_reads"] = len(when)
            row["won"] = len(found - baseline[i])
            row["lost"] = len(baseline[i] - found)
            row["better"] = int(len(found) > len(baseline[i]))
            row["worse"] = int(len(found) < len(baseline[i]))
            row["body_bytes"] = row["bytes"] + row["hint_bytes"]
            row["with64"] = row["body_bytes"] + 64 * (row["signals"] + row["reads"])
            collect(arms[name], row)
    return {
        "support": support,
        "episodes": sum(len(item[2]) for item in data),
        "arms": arms,
    }


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    panels = {}
    for name in PANELS:
        print(name, file=sys.stderr, flush=True)
        panels[name] = assess(*groups(name))
        print(
            name,
            panels[name]["episodes"],
            panels[name]["arms"]["global"]["missed"],
            file=sys.stderr,
            flush=True,
        )
    doc = {
        "plan": PLAN_SHA,
        "credit": CREDIT,
        "trained": list(TRAINED),
        "panels": panels,
    }
    check(doc)
    return doc


def totals(doc, keys=tuple(NEW)):
    result = {"episodes": 0, "groups": 0, "arms": blank()}
    for name in keys:
        panel = doc["panels"][name]
        result["episodes"] += panel["episodes"]
        result["groups"] += panel["support"]["groups"]
        for arm, row in panel["arms"].items():
            collect(result["arms"][arm], row)
    return result


def verdict(doc):
    arms = totals(doc)["arms"]
    baseline = min(arms[name]["missed"] for name in ("periodic", "trained"))
    row = arms["global"]
    missed = row["missed"]
    return {
        "baseline": baseline,
        "missed": missed,
        "ten": bool(baseline and not row["wrong"] and 10 * missed <= baseline),
        "hundred": bool(baseline and not row["wrong"] and 100 * missed <= baseline),
    }


def check(doc):
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    require(doc["credit"] == CREDIT and doc["panels"].keys() == PANELS.keys())
    prior = field.read()
    require(doc["trained"] == list(TRAINED) == prior["trained"])
    for name, panel in doc["panels"].items():
        support, episodes, arms = panel["support"], panel["episodes"], panel["arms"]
        blocks = support["groups"]
        require(0 < support["days"] <= support["packs"] <= blocks)
        require(blocks * 10 <= support["selected_watches"] <= support["source_watches"])
        require(
            support["observations_per_watch"] == 25 and 0 <= episodes <= blocks * 100
        )
        require(set(arms) == set(ARMS))
        if name in field.NEW:
            prev = prior["panels"][name]
            require(
                support == prev["support"]
                and episodes == prev["results"]["all"]["episodes"]
            )
            for arm in CONTROLS:
                require(
                    {k: arms[arm][k] for k in field.METRICS}
                    == prev["results"]["all"]["arms"][arm]
                )
        for arm, row in arms.items():
            require(
                set(row) == set(METRICS)
                and all(type(v) is int and v >= 0 for v in row.values())
            )
            require(row["found"] + row["missed"] == episodes and row["wrong"] == 0)
            require(
                row["found"] == arms["periodic"]["found"] + row["won"] - row["lost"]
            )
            require(row["early"] <= row["found"] <= row["possible"] <= episodes)
            require(row["current"] <= row["possible"] and row["last"] <= row["found"])
            require(row["better"] + row["worse"] <= blocks)
            require(row["reads"] <= 4 * blocks and row["max_reads"] <= 20)
            require(
                row["zero"] <= row["fewer"] and row["fewer"] + row["more"] <= blocks
            )
            require(row["body_bytes"] == row["bytes"] + row["hint_bytes"])
            require(
                row["with64"]
                == row["body_bytes"] + 64 * (row["reads"] + row["signals"])
            )
            require(
                row["discarded"] <= row["signals"]
                and 2 * row["signals"] <= row["hint_bytes"]
            )
            if arm in ("periodic", "trained", "range"):
                require(row["reads"] == 4 * blocks and row["max_reads"] == 4)
            if arm in ("periodic", "trained"):
                require(row["signals"] == row["hint_bytes"] == 0)
            else:
                copies = 2 if arm in ("retry", "correlated") else 1
                require(
                    row["signals"]
                    == copies * arms["range"]["signals"]
                    <= copies * 20 * blocks
                )
                require(row["hint_bytes"] == copies * arms["range"]["hint_bytes"])
            if arm in ("pool_range", "range"):
                require(row["early"] == row["found"])
            if arm not in ("lost", "retry", "correlated", "late"):
                require(row["discarded"] == 0)
        for two, one in (("retry", "global"), ("correlated", "lost")):
            for key in field.METRICS:
                if key not in ("discarded", "signals", "hint_bytes"):
                    require(arms[two][key] == arms[one][key])
        require(
            arms["correlated"]["discarded"]
            == 2 * arms["lost"]["discarded"]
            == 2 * arms["retry"]["discarded"]
        )


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = read()
    if parser.parse_args().replay:
        require(measure() == saved)
    print(verdict(saved))
