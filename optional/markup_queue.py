"""Reconstruct private cart queue order, overlap and on-screen results."""

import argparse
import json
import re
from hashlib import sha256

from . import markup_flight as lab
from .markup_live import END, RUNS, exact, fields, need, parse

PLAN = lab.PLAN.with_name("markup-queue-plan.ko.md")
OUT = lab.OUT.with_name("markup-queue.json")
MODES = ("file", "fileOverlap", "shared", "sharedOverlap")
PRIMARY = {
    "postage": ("rush", 0),
    "price": ("price", 0),
    "slowPost": ("rush", 250),
    "slowPrice": ("price", 250),
}
CONTROLS = {"reprice": ("rush", 0), "revoke": ("rush", 250)}
CASES = PRIMARY | CONTROLS
DELIVERY = {"send", "receipt", "insert", "ack", "screens"}
ROW = (set(lab.ROW) - DELIVERY) | {"trial", "mode", "delay", "kind", "groups", "reset"}
N = lab.N
WIDTH = 4
BLOCKS = N // WIDTH


def measured(run):
    need(run in RUNS)
    return OUT.parent / "measured" / f"markup-queue-{run}.json"


def order(run):
    need(run in RUNS)
    rows = [
        (kind, mode)
        for kind, i in zip(PRIMARY, (0, 1, 3, 2), strict=True)
        for mode in MODES[i:] + MODES[:i]
    ]
    if run == "repeat":
        rows.reverse()
    return rows + [(kind, "sharedOverlap") for kind in CONTROLS]


def private(row, run, i, kind, mode):
    fields(row, ROW)
    name, delay = CASES[kind]
    exact(
        [row[k] for k in ("trial", "kind", "mode", "name", "delay", "method")],
        [i, kind, mode, name, delay, "batch"],
    )
    lab.public(row, name, "batch")
    exact(row["withdrawn"], [])
    ids = list(range(N))
    if run == "repeat":
        ids.reverse()
    exact(row["checks"], ids)
    floor = row["cartAt"]
    current = row["probe"]
    if kind == "reprice":
        reset = row["reset"]
        fields(reset, ("at", "probe"))
        current = lab.live.offer("H")
        exact(reset["probe"], current)
        need(type(reset["at"]) is int and floor < reset["at"])
        floor = reset["at"]
    else:
        need(row["reset"] is None)
    exact(row["carts"], [current] * N)
    return ids, floor


GROUP = DELIVERY | {"checks", "start", "finish", "done", "revokedAt"}
PAIRS = (
    ("fileOverlap", "file"),
    ("sharedOverlap", "shared"),
    ("shared", "file"),
    ("sharedOverlap", "fileOverlap"),
    ("sharedOverlap", "file"),
)


def group(g, kind, ids, probe):
    fields(g, GROUP)
    exact(g["checks"], ids)
    need(all(type(g[k]) is int for k in ("start", "finish", "done")))
    need(g["start"] < g["finish"] <= g["done"])
    messages = [] if kind == "reprice" else ids
    revoke = g["revokedAt"]
    if kind == "revoke" and g["done"] < END:
        need(type(revoke) is int and type(g["receipt"]) is int)
        need(g["done"] <= revoke <= g["receipt"])
        messages = messages[1:]
    else:
        need(revoke is None)
    # The message from the first member of the block is suppressed before local display.
    score = lab.displays(g | {"probe": probe}, kind, messages)
    if g["send"] is not None:
        need(g["receipt"] - g["send"] >= CASES[kind][1] * 1000)
        if revoke is not None:
            score["sent"] += 1
            score["timely_receipts"] += int(g["receipt"] < END)
    return score | {
        "eligible": len(messages),
        "revoked": int(revoke is not None),
        "late_insertions": score["insertions"] - score["hits"],
    }


def completion(g):
    return max(
        g[key] for key in ("done", "receipt", "insert", "ack") if g[key] is not None
    )


def overlap(groups, left, right):
    # Count genuine intersections on a common clock. Neither the four-worker
    # blocks nor the display windows overlap within their own sequence.
    windows = [(g[left], g[right]) for g in groups if g[left] is not None]
    durations = [
        sum(
            max(0, min(g["finish"], end) - max(g["start"], begin))
            for begin, end in windows
        )
        for g in groups
    ]
    return sum(durations), sum(d > 0 for d in durations)


def trial(row, run, i, kind, mode):
    ids, floor = private(row, run, i, kind, mode)
    groups = row["groups"]
    need(isinstance(groups, list) and len(groups) == BLOCKS)
    counts = []
    shown = []
    first = None
    for j, g in enumerate(groups):
        chunk = ids[WIDTH * j : WIDTH * (j + 1)]
        score = group(g, kind, chunk, row["probe"])
        if j and mode.endswith("Overlap"):
            prev = groups[j - 1]
            need(prev["finish"] <= g["start"] <= prev["done"])
        else:
            need(g["start"] >= floor)
        need(g["done"] >= floor)
        floor = completion(g)
        counts.append(score)
        if score["hits"]:
            shown.extend(s["id"] for s in g["screens"])
            if first is None:
                first = g["ack"]
    need(floor <= row["done"])
    delivery_us, delivery_blocks = overlap(groups, "send", "receipt")
    screen_us, screen_blocks = overlap(groups, "insert", "ack")
    return {
        "counts": dict(lab.live.sum_counts(counts))
        | {
            "delivery_overlap_us": delivery_us,
            "delivery_overlap_blocks": delivery_blocks,
            "screen_overlap_us": screen_us,
            "screen_overlap_blocks": screen_blocks,
            "cart_us": sum(g["finish"] - g["start"] for g in groups),
        },
        "first_us": first,
        "last_cart_us": groups[-1]["finish"],
        "shown": shown,
        "positions": [int(i in shown) for i in ids],
    }


def shared_stats(data, start):
    stats = data["shared"]
    fields(stats, ("startup_us", "warm_hits", "final_hits", "batches"))
    duration = stats["startup_us"]
    need(type(duration) is int and 0 < duration <= start["finish"] - start["start"])
    exact(
        stats["batches"],
        BLOCKS * sum(m.startswith("shared") for _, m in order(data["run"])),
    )
    for key in ("warm_hits", "final_hits"):
        values = stats[key]
        need(
            isinstance(values, list)
            and len(values) == WIDTH
            and all(type(v) is int and v >= 0 for v in values)
        )
    need(
        all(
            end >= begin + stats["batches"]
            for begin, end in zip(stats["warm_hits"], stats["final_hits"], strict=True)
        )
    )


def audit(run, data):
    fields(
        data,
        (
            "run",
            "browser",
            "plan_sha256",
            "end",
            "enrollments",
            "orders",
            "quoteCount",
            "cartCount",
            "shared",
            "rows",
        ),
    )
    need(data["run"] == run and run in RUNS)
    need(data["plan_sha256"] == sha256(PLAN.read_bytes()).hexdigest())
    need(
        isinstance(data["browser"], str)
        and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", data["browser"])
    )
    rows = data["rows"]
    need(isinstance(rows, list))
    scores = {}
    started = False
    for i, ((kind, mode), row) in enumerate(zip(order(run), rows, strict=True)):
        try:
            score = trial(row, run, i, kind, mode)
            cold = mode.startswith("shared") and not started
            if cold:
                shared_stats(data, row["groups"][0])
                started = True
            scores[kind, mode] = score | {"cold": cold}
        except ValueError as err:
            raise ValueError(f"Invalid queue trial {run}/{kind}/{mode}") from err
    n = len(rows)
    exact(
        [data[k] for k in ("end", "enrollments", "orders", "quoteCount", "cartCount")],
        [END, n * N, 0, n * 2, n * (N + 1) + 1],
    )
    return scores


def totals(rows):
    counts = dict(lab.live.sum_counts(r["counts"] for r in rows))
    positions = [sum(p) for p in zip(*(r["positions"] for r in rows), strict=True)]
    need(sum(positions) == counts["hits"])
    need(counts["hits"] + counts["expired"] == counts["eligible"])
    return {
        **counts,
        "trials": len(rows),
        "checks": len(rows) * N,
        "positions": positions,
        "last_four": sum(positions[-WIDTH:]),
        "first_us": [r["first_us"] for r in rows],
        "last_cart_us": [r["last_cart_us"] for r in rows],
    }


def compare(matched):
    paired = {}
    for new, ref in PAIRS:
        counts = {"gained": 0, "lost": 0, "both": 0, "neither": 0}
        for a, n in matched:
            x, y = (set(a[n, m]["shown"]) for m in (new, ref))
            for i in range(N):
                counts[lab.live.outcome(i in x, i in y)] += 1
        paired[f"{new}_vs_{ref}"] = counts
    return {
        "totals": {m: totals([a[n, m] for a, n in matched]) for m in MODES},
        "paired": paired,
    }


def aggregate(audits):
    matched = [(a, n) for a in audits for n in PRIMARY]
    warm = [(a, n) for a, n in matched if not any(a[n, m]["cold"] for m in MODES)]
    rows = sum(len(a) for a in audits)
    probes = rows + len(audits)
    return {
        **compare(matched),
        "warm": compare(warm),
        "cases": {
            n: {m: totals([a[n, m] for a in audits]) for m in MODES} for n in PRIMARY
        },
        "controls": {
            n: totals([a[n, "sharedOverlap"] for a in audits]) for n in CONTROLS
        },
        "accounting": {
            "restarts": len(audits),
            "enrollments": rows * N,
            "public_gets": rows * (N + 1),
            "quote_reads": rows * 2,
            "probes": probes,
            "agent_carts": rows * N,
            "all_carts": rows * N + probes,
            "orders": 0,
        },
    }


def report():
    raw = {run: measured(run).read_bytes() for run in RUNS}
    records = {run: parse(b) for run, b in raw.items()}
    audits = {run: audit(run, record) for run, record in records.items()}
    timestamps = [
        tuple(r["arrivals"]) for record in records.values() for r in record["rows"]
    ]
    need(len(timestamps) == len(set(timestamps)))
    runs = {}
    for run, a in audits.items():
        cold = [list(k) for k, v in a.items() if v["cold"]]
        need(len(cold) == 1)
        runs[run] = {
            "cold": cold[0],
            "shared": records[run]["shared"],
            "totals": compare([(a, n) for n in PRIMARY])["totals"],
        }
    return {
        "plan_sha256": sha256(PLAN.read_bytes()).hexdigest(),
        "measured_sha256": {run: sha256(b).hexdigest() for run, b in raw.items()},
        "deadline_us": END,
        "runs": runs,
        "pooled": aggregate(list(audits.values())),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    doc = report()
    if args.write:
        OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    exact(parse(OUT.read_bytes()), doc)
    print("Verified cart scheduling and on-time displays", doc["pooled"]["accounting"])


if __name__ == "__main__":
    main()
