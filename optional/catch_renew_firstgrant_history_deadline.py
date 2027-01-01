"""Independent finite waiting windows triggered by count or the oldest pending request."""

import json
from pathlib import Path

from . import catch_renew_firstcover_history as prior
from . import catch_renew_firstgrant_history_match as match

source, need = match.records, match.need
ROOT = source.ROOT
PLAN = ROOT / "research/catch-renew-firstgrant-history-deadline-plan.ko.md"
OUT = ROOT / "results/catch-renew-firstgrant-history-deadline.json"
POLICIES = {
    "immediate": (1, 0),
    "count16": (16, 8000),
    "count64": (64, 8000),
    "oldest16": (16, 1899),
    "oldest64": (64, 1899),
    "nominal16": (16, 1875),
}
PATTERNS = ("regular", "mixed", "bursts")


def clock(n, mode, day):
    at = 0
    for i in range(n):
        yield at
        block = i // 128 if mode == "bursts" else i
        at += 125 if mode == "regular" else (20, 125, 500)[(block + day) % 3]


def windows(events, count, timeout):
    waiting = []
    stop = 0
    for event in events:
        at, _ = event
        if waiting and at > stop:
            yield stop, waiting
            waiting = []
        if not waiting:
            stop = at + timeout
        waiting.append(event)
        if len(waiting) == count:
            yield at, waiting
            waiting = []
    if waiting:
        yield stop, waiting


def assess(events, count, timeout):
    ok = []
    used = set()
    spent = gross = groups = filled = late = stock = money = 0
    delays = []
    for close, batch in windows(events, count, timeout):
        groups += 1
        filled += int(len(batch) == count)
        gross += sum(r.cost for _, r in batch)
        for at, r in sorted(batch, key=lambda entry: entry[1].cost):
            elapsed = close + 100 - at
            need(100 <= elapsed <= timeout + 100)
            if elapsed >= 2000:
                late += 1
            elif spent + r.cost > gross // 4:
                money += 1
            elif not used.isdisjoint(r.items):
                stock += 1
            else:
                ok.append(r)
                used.update(r.items)
                spent += r.cost
                delays.append(elapsed)
                need(spent <= gross // 4)
    audit = match.audit(ok, {r for _, r in events}, gross // 4, 1)
    need(audit["face"] == spent and len(ok) + late + stock + money == len(events))
    need(late == 0 or timeout >= 1900)
    return audit | {
        "groups": groups,
        "filled": filled,
        "late": late,
        "funds": money,
        "stock": stock,
        "elapsed": sum(delays),
        "max": max(delays, default=0),
    }


def summarize(raw):
    all_groups = {key: [] for key in PATTERNS}
    for market, site in raw["markets"].items():
        for store, item in site["stores"].items():
            for day, entries in enumerate(item["requests"]):
                key = f"{market}/{store}/{day}"
                order = sorted(
                    (match.request(key, p, w, c) for p, w, c, *_ in entries if c),
                    key=lambda r: r.rank,
                )
                if not order:
                    continue
                for mode in PATTERNS:
                    events = list(zip(clock(len(order), mode, day), order, strict=True))
                    all_groups[mode].append(
                        {k: assess(events, *v) for k, v in POLICIES.items()}
                    )
    results = {}
    for mode, rows in all_groups.items():
        results[mode] = prior.add(rows)
        for name, r in results[mode].items():
            r["max"] = max(v[name]["max"] for v in rows)
            need(r["max"] < 2000)
    return {
        "plan": source.sim.SHA(PLAN),
        "code": source.sim.SHA(Path(__file__)),
        "modes": results,
    }


def check(raw, online):
    data = summarize(raw)
    need(data == json.loads(OUT.read_bytes()))
    for mode in data["modes"].values():
        for key, value in mode.items():
            if key == "immediate":
                need(value["awards"] == online["all"]["decisions"]["block1"]["awards"])
            need(
                value["awards"] + value["late"] + value["funds"] + value["stock"]
                == online["all"]["rows"]
            )
            need(value["face"] <= online["all"]["budget"])
    return data
