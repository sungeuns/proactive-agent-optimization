"""Offline audit of synthetic bursts and the resulting local Woo HTTP calls."""

import argparse
import json
from itertools import product
from pathlib import Path
from statistics import median

from . import catch_renew_crossing_woo as lab
from .catch_renew_crossing_woo import SHIPPING, SKU, check, digest, same

STEM = "catch-renew-crossing-merge"
PATH = lab.PATH.with_name(STEM + ".json")
PLAN = lab.PLAN.with_name(STEM + "-plan.ko.md")
LIVE = lab.LIVE.with_name("catch_renew_crossing_merge_live.py")
ACTIVE = PATH.with_name(STEM + "-active.json")
PINS = {
    PLAN.with_name(
        STEM + "-active-plan.ko.md"
    ): "ee6e6b891b450e0c36859de5af2989d829a34774671cf752c9aee26e9f78b7da",
    LIVE.with_name(
        "catch_renew_crossing_merge_active_live.py"
    ): "bdbdeef8009a9e764aa3fbc59e1199c9494a7a8cfd418445e82371a7a87d6900",
    PLAN: "9b8897c3f6ed61bf09a0fd9dc40ff1be921b3de05e310ec86530583f24b9f5eb",
    LIVE: "3fa8b9b1b9cfe1de735c67978ddcf5e5e4898eca3600ab3dbd6962e56c6e6e09",
}
CAPTURE = "f1aadcd17264c2a3b44f86dd0f00df21a2b9f8745c49ea8fe21642b3fbf16b0a"
WAVES = ("same", "mixed", "split")
ACTIVE_PIN = "336b8c10e6d1be125e7d34fb61df4ff488497a6158bdee817f7cdd9d28318aca"
ARMS = ("direct", "inflight", "grouped")


def read(active=False):
    for path, pin in (lab.PINS | PINS).items():
        check(digest(path.read_bytes()) == pin, "evidence changed")
    raw = (ACTIVE if active else PATH).read_bytes()
    check(digest(raw) == (ACTIVE_PIN if active else CAPTURE), "capture changed")
    return json.loads(raw)


def ms(t):
    return round(t / 1e6, 3)


def verify_wave(row, rep, name, arm, metrics):
    same([row[k] for k in ("rep", "name", "arm")], [rep, name, arm], "wave order")
    wall = row["ns"]
    check(type(wall) is int and wall > 0, "wall time")
    # Different shipping zones remain separate, even for the same rejected product.
    pair = ("04524", "OW-A")
    mix = list(product(SHIPPING, SKU))[:: -1 if rep else 1]
    agents = mix * 4 if name == "mixed" else [pair] * 64
    if arm == "direct":
        jobs = agents
        indices = list(range(64))
    elif name == "mixed":
        jobs = mix
        indices = list(range(16)) * 4
    elif name == "split":
        jobs = [pair] * 8
        indices = [i // 8 for i in range(64)]
    else:
        jobs = [pair]
        indices = [0] * 64
    previous = 0
    costs = []
    for job, (z, k) in zip(row["work"], jobs, strict=True):
        same([job["zone"], job["sku"]], [z, k], "scope")
        check(0 <= previous <= job["begin"] < job["end"] <= wall, "worker overlap")
        cost = lab.audit_row(job["row"], z, k, 0, "one", metrics)
        check(cost["elapsed"] <= job["end"] - job["begin"], "worker duration")
        costs.append(cost)
        previous = job["end"]

    delays = []
    seen = set()
    queued = 0
    accepted = eligible = held = out = 0
    last_arrival = 0
    boundary = 0
    last_finish = 0
    for i, (agent, pair, index) in enumerate(
        zip(row["agents"], agents, indices, strict=True)
    ):
        arrival, finish, num, bill = agent
        same(num, index, "unexpected sharing")
        job = row["work"][index]
        if name == "split" and i % 8 == 0:
            boundary = last_finish
            check(boundary < job["begin"], "completed check reused")
        check(
            all(type(t) is int for t in (arrival, finish, job["begin"], job["end"])),
            "timing",
        )
        check(
            max(last_arrival, boundary) < arrival < job["end"] <= finish <= wall,
            "in-flight window",
        )
        if arm == "direct" or (arm == "inflight" and index not in seen):
            check(arrival <= job["begin"], "early dispatch")
        if arm == "inflight" and index in seen and arrival < job["begin"]:
            queued += 1
        seen.add(index)
        last_arrival = arrival
        last_finish = max(last_finish, finish)
        same(bill, lab.bill(*pair), "agent answer")
        accepted += int(bill["status"] == 201)
        eligible += int(bill.get("total", 100001) <= 100000)
        held += int(bill.get("error") == lab.HELD)
        out += int(bill.get("error") == lab.OUT)
        delays.append(finish - arrival)
    return {
        "rep": rep,
        "name": name,
        "arm": arm,
        "http": len(costs),
        "callbacks": sum(c["callbacks"] for c in costs),
        "bytes": sum(c["tx"] + c["rx"] for c in costs),
        "wall_ms": ms(wall),
        "median_ms": ms(median(delays)),
        "p95_ms": ms(sorted(delays)[60]),
        "max_ms": ms(max(delays)),
        "answers": len(delays),
        "joined_before_work": queued,
        "accepted": accepted,
        "eligible": eligible,
        "held": held,
        "out": out,
    }


def audit(doc, active=False):
    lab.validate_install(doc)
    check(doc["public"]["at"] < doc["after"]["at"], "shop chronology")
    same(doc["after"], doc["public"] | {"at": doc["after"]["at"]}, "public conditions")
    schedule = list(product(WAVES, ARMS))
    order = [(0, *p) for p in schedule] + [(1, *p) for p in reversed(schedule)]
    if active:
        order = [
            (i // 2, "same", arm)
            for i, arm in enumerate(("direct", "inflight", "inflight", "direct"))
        ]
    metrics = iter(doc["metrics"])
    rows = [
        verify_wave(row, *key, metrics)
        for row, key in zip(doc["runs"], order, strict=True)
    ]
    check(not list(metrics), "extra server observations")
    if active:
        for r, summary in zip(doc["runs"], rows, strict=True):
            first = r["work"][0]
            sent, received = r["sent"], r["read"]
            check(
                type(sent) is int
                and type(received) is int
                and first["begin"] < sent < received < first["end"],
                "socket window",
            )
            check(received - sent <= first["row"]["trace"][0][7], "wire duration")
            followers = [x[0] for x in r["agents"][1:]]
            check(sent < min(followers) <= max(followers) < received, "active overlap")
            summary["arrived_during_request"] = len(followers)
            summary["wire_window_ms"] = ms(received - sent)
    check(
        sum(x["ns"] for x in doc["runs"])
        <= (1 + doc["after"]["at"] - doc["public"]["at"]) * 1_000_000,
        "wall duration",
    )
    return rows


def verified(active=False):
    return audit(read(active), active)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fresh", type=Path)
    parser.add_argument("--active", action="store_true")
    args = parser.parse_args()
    f = args.fresh
    print(
        json.dumps(
            audit(json.loads(f.read_bytes()), args.active)
            if f
            else verified(args.active),
            indent=2,
        )
    )
