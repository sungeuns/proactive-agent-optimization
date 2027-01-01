"""Offline seller batching potential at collector timestamps, not merchant event times."""

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from datetime import timedelta
from itertools import groupby
from pathlib import Path

from . import lantern_tag_panel as tag
from . import lantern_tap_panel as tap
from . import patrol_history as patrol

OUT = patrol.ROOT / "results/measured/lantern-sprint-panel.json"
PIN = "107b9e7173b093640006e540a8d4fc9a9283f58723408132e8395e9494a08078"
MIN_BATCHES = 5
TARGET = 10
CAP = 32
SCOPES = ("total", "shipping_only")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent seller batching evidence")


def ratio(n, d):
    return round(n / d, 4) if d else None


def summarize(events, cutoff, visible):
    """Each event count is the number of distinct items falling at one observation."""
    before = defaultdict(Counter)
    after = defaultdict(Counter)
    days = set()
    for (seller, second), count in events.items():
        day = second // 86400
        row = (before if day <= cutoff else after)[seller]
        row["drops"] += count
        row["batches"] += 1
        row["capped"] += (count + CAP - 1) // CAP
        days.add((seller, day))

    def dense(row):
        return row["drops"] >= TARGET * row["batches"]

    eligible = {s for s in before if before[s]["batches"] >= MIN_BATCHES}
    chosen = {s for s in eligible if dense(before[s])}
    active = chosen & after.keys()
    winners = {s for s in active if dense(after[s])}
    new = after.keys() - before.keys()
    require(after.keys() <= visible)

    def volume(sellers):
        return {
            "sellers": len(sellers),
            **{
                field: sum(after[s][field] for s in sellers)
                for field in ("drops", "batches", "capped")
            },
        }

    return {
        "drops": sum(events.values()),
        "seller_seconds": len(events),
        "seller_days": len(days),
        "first": {
            "sellers": len(before),
            "drops": sum(row["drops"] for row in before.values()),
            "eligible": len(eligible),
            "chosen": len(chosen),
        },
        "second": {
            "all": volume(after),
            "new_to_drops": volume(new),
            "chosen_unseen": len(chosen - visible),
            "chosen_visible_no_drop": len((chosen & visible) - after.keys()),
            "chosen_active": volume(active),
            "chosen_dense": volume(winners),
            "all_dense": volume({s for s in after if dense(after[s])}),
        },
    }


def scan(products, start, end):
    """Use the later date of a consecutive-day pair, including the split boundary."""
    cutoff = (start + end) // 2
    visible = set()
    events = {scope: Counter() for scope in SCOPES}
    audit = Counter(valid=0, pairs=0, extra_rows=0, conflicts=0)
    for _, calendar in products:
        for day, (t, offers, raw_count) in calendar.items():
            if not start <= day <= end:
                continue
            audit["extra_rows"] += raw_count - len(offers)
            previous = (
                calendar[day - 1][1] if day > start and day - 1 in calendar else {}
            )
            for seller, value in offers.items():
                if isinstance(value, str):
                    audit["conflicts"] += int(value == "conflict")
                    continue
                audit["valid"] += 1
                if day > cutoff:
                    visible.add(seller)
                old = previous.get(seller)
                if old is None or isinstance(old, str) or old[2:] != value[2:]:
                    continue
                audit["pairs"] += 1
                if sum(value[:2]) < sum(old[:2]):
                    events["total"][seller, t] += 1
                    if value[0] == old[0]:
                        events["shipping_only"][seller, t] += 1
    return {
        "first_end": (patrol.DAY0 + timedelta(days=cutoff)).isoformat(),
        "audit": audit,
        **{k: summarize(v, cutoff, visible) for k, v in events.items()},
    }


def source(path, expected):
    with gzip.open(path, "rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == expected)
    panels = {}
    with gzip.open(path, "rb") as stream:
        rows = (line.rstrip(b"\n").split(b"\t") for line in stream)
        for key, group in groupby(rows, key=lambda row: row[0]):
            if key == b"#":
                continue
            require(key.decode() not in panels)
            bounds = map(tag.day_number, patrol.WINDOWS[int(key)])
            panels[key.decode()] = scan(tag.products(group), *bounds)
    return panels


def review(summary):
    first, second = summary["first"], summary["second"]
    total, active = second["all"], second["chosen_active"]
    won, new = second["chosen_dense"], second["new_to_drops"]
    for group in (total, active, won, new, second["all_dense"]):
        require(
            0
            <= group["sellers"]
            <= group["batches"]
            <= group["capped"]
            <= group["drops"]
        )
        require(group["drops"] <= CAP * group["capped"])
    for field in total:
        require(won[field] <= active[field] <= total[field] - new[field])
        require(won[field] <= second["all_dense"][field] <= total[field])
    require(first["drops"] + total["drops"] == summary["drops"])
    require(summary["seller_days"] <= summary["seller_seconds"] <= summary["drops"])
    require(first["chosen"] <= first["eligible"] <= first["sellers"])
    require(first["chosen"] * MIN_BATCHES * TARGET <= first["drops"])
    require(
        first["chosen"]
        == active["sellers"]
        + second["chosen_unseen"]
        + second["chosen_visible_no_drop"]
    )
    require(won["drops"] >= TARGET * won["batches"])
    # Non-selected sellers still pay one start per item in the targeted policy.
    outside = total["drops"] - active["drops"]
    return {
        "retained_fraction": ratio(won["sellers"], first["chosen"]),
        "covered_fraction": ratio(active["drops"], total["drops"]),
        "dense_covered_fraction": ratio(won["drops"], total["drops"]),
        "chosen_factor": ratio(active["drops"], active["batches"]),
        "chosen_capped_factor": ratio(active["drops"], active["capped"]),
        "targeted_fleet_factor": ratio(total["drops"], outside + active["batches"]),
        "all_fleet_factor": ratio(total["drops"], total["batches"]),
    }


def package(path=None):
    require(patrol.digest(tap.OUT) == tap.PIN)
    prior = json.loads(tap.OUT.read_bytes())
    digest = prior["daily_sha256"]
    panels = source(path, digest) if path else json.loads(OUT.read_bytes())["panels"]
    require(set(panels) == set(prior["source"]))
    results = {}
    for key, panel in panels.items():
        world = prior["source"][key]["world"]
        audit = panel["audit"]
        require(audit["valid"] == world["valid"])
        require(
            audit["pairs"]
            == world["valid"] - world["new"] - world["back"] - world["flags"]
        )
        require(
            panel["shipping_only"]["drops"] <= panel["total"]["drops"] == world["drop"]
        )
        results[key] = {scope: review(panel[scope]) for scope in SCOPES}
    return {
        "credit": {
            **patrol.CREDIT,
            "changes": "Aggregate drop counts and modeled seller batches at collector timestamps. No identifiers.",
        },
        "daily_sha256": digest,
        "min_batches": MIN_BATCHES,
        "target": TARGET,
        "cap": CAP,
        "panels": panels,
        "results": results,
    }


def verify(path=None):
    require(patrol.digest(OUT) == PIN)
    doc = package(path)
    require(tag.canonical(doc) == OUT.read_bytes())
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs="?", type=Path, const=patrol.CACHE)
    print(json.dumps(verify(parser.parse_args().replay)["results"], indent=2))
