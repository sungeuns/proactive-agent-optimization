"""Retry a missed price revision without renewing its original observation time."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter
from heapq import merge

from optional import bell_history as b

OUT = b.OUT.with_name("bell-recover.json")
H = 3600
LAG = 600
HOURS = (6, 12, 24)
FAULTS = ("clean", "target", "loss50", "silent12")
ARMS = ("none", *(f"{k}{h}" for h in HOURS for k in ("direct", "repeat", "short")))
FIELDS = (
    "first",
    "both",
    "alerts",
    "carts",
    "same",
    "failed",
    "extra_checks",
    "extra_exits",
    "extra_entries",
    "expired",
    "duplicates",
)


def lost(fault, t, draw, exit_at, original=True):
    if fault == "target":
        return original and t == exit_at
    if fault == "loss50":
        return draw < 50
    if fault == "silent12":
        return 6 * H <= t % b.DAY < 18 * H
    b.require(fault == "clean")
    return False


def schedule(w, index):
    # Same random outcome for a given slot in all cadences and lifetimes.
    slots = []
    j = 0
    for at in range(6 * H, b.END, 6 * H):
        while j < len(w.pulses) and w.pulses[j].time <= at:
            j += 1
        if not j:
            continue
        s = w.pulses[j - 1]
        if s.time == at or not s.amount or at >= s.time + 48 * H:
            continue
        key = f"retry-v1/{index}/{at}".encode()
        draw = int.from_bytes(hashlib.sha256(key).digest()[:8], "big") % 100
        slots.append((at, s, draw))
    return slots


def simulate(w, cap, truth, tape, ttl=48 * H):
    _, marks = truth
    seen = ready = 0
    inside = False
    used = 1
    hits = []
    same = failed = extra = exits = entries = expired = duplicates = 0
    for at, kind, version, amount in tape:
        if used == 4 or len(hits) == 2:
            break
        if at < ready:
            continue
        deadline = b.END
        if kind == 2:
            if not inside:
                continue
        else:
            deadline = min(deadline, version + ttl)
            if at >= deadline:
                expired += 1
                continue
            if version <= seen:
                duplicates += 1
                continue
            seen = version
            if not amount or (amount <= cap) == inside:
                continue
        used += 1
        extra += int(bool(kind))
        ready = at + b.PRIVATE
        i = bisect_right(w.times, at) - 1
        p = w.amounts[i]
        if (
            not p
            or ready >= deadline
            or i + 1 < len(w.times)
            and w.times[i + 1] <= ready
        ):
            failed += 1
            continue
        if inside == (p <= cap):
            same += 1
        elif p <= cap:
            hits.append(marks[i])
            entries += int(bool(kind))
        else:
            exits += int(bool(kind))
        inside = p <= cap
    return (
        int(1 in hits),
        int(hits == [1, 2]),
        len(hits),
        used,
        same,
        failed,
        extra,
        exits,
        entries,
        expired,
        duplicates,
    )


def collect(w, index, results):
    cap = w.amounts[0] - 20
    truth = b.episodes(w, cap)
    starts = truth[0]
    exit_at = next(
        (
            t
            for t, p in zip(w.times, w.amounts, strict=True)
            if starts and t > starts[0] and p > cap
        ),
        None,
    )
    grid = schedule(w, index)
    clocks = {
        h: [(t + LAG, 2, 0, 0) for t in range(h * H, b.END, h * H)] for h in HOURS
    }
    for fault, stats in results.items():
        original = []
        missed = False
        for s in w.pulses:
            if lost(fault, s.time, s.draw, exit_at):
                missed |= s.time == exit_at
            elif s.time + LAG < b.END:
                original.append((s.time + LAG, 0, s.time, s.amount))
        base = simulate(w, cap, truth, original)
        target = bool(len(starts) >= 2 and missed and base[0])
        for name, n in (
            ("watches", 1),
            ("first", int(bool(starts))),
            ("both", int(len(starts) >= 2)),
            ("missed", int(missed and len(starts) >= 2)),
            ("target", int(target)),
            ("sent", len(w.pulses)),
            ("received", len(original)),
        ):
            stats["counts"][name] += n

        def add(key, row, sent=0, received=0, *, stats=stats, base=base, target=target):
            vals = stats["arms"][key]
            b.sum_into(
                vals,
                (
                    *row,
                    sent,
                    received,
                    int(row[1] > base[1]),
                    int(row[1] < base[1]),
                    int(target) * row[1],
                    int(target and row[1] > base[1]),
                    int(target and row[1] < base[1]),
                ),
            )

        add("none", base)
        repeats = [
            (at, s, not lost(fault, at, draw, exit_at, False)) for at, s, draw in grid
        ]
        for h in HOURS:
            add(f"direct{h}", simulate(w, cap, truth, merge(original, clocks[h])))
            for key, ttl in (("repeat", 48 * H), ("short", 12 * H)):
                sent = 0
                more = []
                for at, s, ok in repeats:
                    if at % (h * H) or at >= s.time + ttl:
                        continue
                    sent += 1
                    if ok:
                        more.append((at + LAG, 1, s.time, s.amount))
                add(
                    f"{key}{h}",
                    simulate(w, cap, truth, merge(original, more), ttl),
                    sent,
                    len(more),
                )


def run():
    _, panels = b.load(b.history.ARCHIVE)
    fields = (
        *FIELDS,
        "sent",
        "received",
        "gain",
        "loss",
        "target_both",
        "target_gain",
        "target_loss",
    )
    results = {
        f: {"counts": Counter(), "arms": {k: [0] * len(fields) for k in ARMS}}
        for f in FAULTS
    }
    for phase, group in zip(b.PHASES, panels["diesel"][1:], strict=True):
        for i, w in enumerate(group):
            collect(w, f"{phase}/{i}", results)
        print(phase, flush=True)
    for stats in results.values():
        stats["arms"] = {
            k: dict(zip(fields, v, strict=True)) for k, v in stats["arms"].items()
        }
    return {"sha256": b.history.DIGEST, "scenarios": results}


def verify(d):
    b.require(d["sha256"] == b.history.DIGEST and set(d["scenarios"]) == set(FAULTS))
    prior = json.loads(b.OUT.read_bytes())["panels"]["diesel20"]
    for f, s in d["scenarios"].items():
        c = s["counts"]
        a = s["arms"]
        b.require(set(a) == set(ARMS))
        base = a["none"]
        b.require(
            (c["watches"], c["first"], c["both"], c["sent"])
            == (11512, 9389, 996, 172514)
        )
        b.require(0 <= c["target"] <= c["missed"] <= 996)
        b.require(c["received"] <= c["sent"])
        b.require(base["extra_checks"] == base["gain"] == base["loss"] == 0)
        if f == "clean":
            b.require(c["missed"] == 0)
        if f == "target":
            b.require(c["missed"] == c["both"])
        if f in ("clean", "loss50"):
            _, rows, _ = b.aggregate(prior, f)
            b.require(
                all(
                    base[k] == rows["total"][k]
                    for k in ("first", "both", "alerts", "carts", "same", "failed")
                )
            )
        for k, r in a.items():
            b.natural(r.values())
            b.require(c["watches"] <= r["carts"] <= 4 * c["watches"])
            b.require(r["both"] <= r["first"] <= c["first"])
            b.require(r["both"] + r["loss"] == base["both"] + r["gain"] <= c["both"])
            b.require(
                r["target_both"] + r["target_loss"]
                == base["target_both"] + r["target_gain"]
                <= c["target"]
            )
            b.require(r["target_both"] <= r["both"])
            b.require(r["target_gain"] <= r["gain"] and r["target_loss"] <= r["loss"])
            b.require(r["both"] + r["first"] <= r["alerts"] <= 2 * c["first"])
            valid = r["carts"] - c["watches"] - r["failed"] - r["same"]
            b.require(3 * r["both"] <= valid)
            b.require(r["extra_entries"] <= r["alerts"])
            b.require(r["extra_exits"] <= valid - r["alerts"])
            b.require(
                r["extra_exits"] + r["extra_entries"]
                <= r["extra_checks"]
                <= r["carts"] - c["watches"]
            )
            b.require(r["received"] <= r["sent"])
            if k.startswith("direct") or k == "none":
                b.require(
                    r["sent"] == r["extra_entries"] == 0 and r["first"] == base["first"]
                )
            else:
                b.require(r["extra_checks"] <= r["received"])
        for h in HOURS:
            b.require(a[f"short{h}"]["sent"] <= a[f"repeat{h}"]["sent"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    d = json.loads(OUT.read_bytes())
    verify(d)
    if args.replay:
        b.require(run() == d)
    for f, s in d["scenarios"].items():
        print(f, s["counts"], {k: r["both"] for k, r in s["arms"].items()})


if __name__ == "__main__":
    main()
