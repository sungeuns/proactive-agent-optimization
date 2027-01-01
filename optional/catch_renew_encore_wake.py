"""Keep the same cohort and charge one inspection per complete 7-day block."""

import argparse
import json
from pathlib import Path

from . import catch_renew_encore_data as data

PLAN = data.ROOT / "research/catch-renew-encore-wake-plan.ko.md"
OUT = data.ROOT / "results/measured/catch-renew-encore-wake.json"
PIN = "6f629ae630868207b911c22755f230adcf0386e4891da3a9c98f1c98ba316c35"
FIXED = tuple(f"d{i}" for i in range(1, 8))
EVENTS = ("observed", "changed", "drop", "five", "cross")
LABELS = FIXED + EVENTS + tuple(k + "_late" for k in EVENTS)


def measure(prices):
    """Signal days are chosen from relative days alone before inspection outcomes."""
    first = next((i for i, v in enumerate(prices) if v > 0), None)
    if first is None:
        return None
    cap = prices[first] * 95 // 100
    prior = next(
        (i for i in range(first + 7, len(prices), 7) if 0 < prices[i] <= cap), None
    )
    if prior is None:
        return None
    a = prices[prior + 1 :]
    blocks = len(a) // 7
    end = blocks * 7
    # i=0 means the very next calendar day after earlier confirmation.
    episode = [None] * len(a)
    signals = [[] for _ in EVENTS]
    start = []
    prev = prices[prior]
    for i, val in enumerate(a):
        if val <= 0:
            continue
        crossed = prev > cap >= val
        if crossed:
            start.append(i)
        if val <= cap and start:
            episode[i] = len(start)
        if i < end:
            for j, event in enumerate(
                (True, val != prev, val < prev, 100 * val <= 95 * prev, crossed)
            ):
                if event:
                    signals[j].append(i)
        prev = val
    # A different public trigger can advance a check but cannot move the next block.
    visits = [list(range(day, end, 7)) for day in range(7)]
    for shift in (0, 1):
        for signal in signals:
            dates = list(range(6, end, 7))
            for i in signal:
                day = i + shift
                if day < end:
                    dates[day // 7] = min(dates[day // 7], day)
            visits.append(dates)
    full = [all(v > 0 for v in a[i : i + 7]) for i in range(0, end, 7)]
    complete = {n + 1 for n, i in enumerate(start) if i < end and full[i // 7]}
    hit = [{episode[i] for i in dates if episode[i]} for dates in visits]
    base = hit[6]
    scores = {}
    for j, (label, selected, found) in enumerate(zip(LABELS, visits, hit, strict=True)):
        scores[label] = (
            len(found),
            len(found - base),
            len(base - found),
            sum(a[i] > 0 for i in selected),
            len(signals[(j - 7) % 5]) if j >= 7 else 0,
            len(found & complete),
            sum(
                episode[i] in complete and start[episode[i] - 1] == i for i in selected
            ),
        )
    return (len(start), blocks, sum(i >= end for i in start), len(complete), scores)


def cohort(panel):
    totals = [0] * 5
    rows = {k: [0] * 7 for k in LABELS}
    for a in panel.values():
        m = measure(a)
        if m is None:
            continue
        later, blocks, tail, complete, scores = m
        for i, v in enumerate((1, later, blocks, tail, complete)):
            totals[i] += v
        for k, row in scores.items():
            for i, v in enumerate(row):
                rows[k][i] += v
    cols = (
        "found",
        "recovered",
        "lost",
        "reads",
        "signals",
        "complete",
        "same_day_complete",
    )
    return {
        **dict(
            zip(("first", "later", "blocks", "tail", "complete"), totals, strict=True)
        ),
        "arms": {k: dict(zip(cols, v, strict=True)) for k, v in rows.items()},
    }


def collect(cache):
    sample = json.loads(data.RESULT.read_bytes())
    out = {"plan": data.digest(PLAN), "source": data.digest(data.RESULT)}
    for q, m in (("q1", 1), ("q2", 4)):
        panel, meta = data.read(cache, m)
        data.need(meta == sample[q]["meta"])
        out[q] = cohort(panel)
        del panel
    return out


def verify(out):
    data.need(
        out["plan"] == data.digest(PLAN)
        and out["source"] == data.digest(data.RESULT) == data.RESULT_HASH
    )
    sample = json.loads(data.RESULT.read_bytes())
    for q in ("q1", "q2"):
        d = out[q]
        ref = sample[q]["runs"]["95_7"]
        data.need((d["first"], d["later"]) == (ref["first"], ref["later"]))
        data.need(set(d["arms"]) == set(LABELS))
        base = d["arms"]["d7"]
        data.need(base["found"] == ref["all"]["new"] and base["reads"] == ref["reads"])
        for k, v in d["arms"].items():
            data.need(v["found"] == base["found"] + v["recovered"] - v["lost"])
            data.need(0 <= v["same_day_complete"] <= v["complete"] <= d["complete"])
            data.need(
                v["found"] <= min(v["reads"], d["later"] - d["tail"])
                and v["reads"] <= d["blocks"]
            )
            data.need(
                v["signals"] <= 7 * d["blocks"] and (k not in FIXED or not v["signals"])
            )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cache", type=Path, default=data.CACHE)
    p.add_argument("--replay", action="store_true")
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    if args.write:
        out = collect(args.cache)
        verify(out)
        OUT.write_text(json.dumps(out, sort_keys=True, indent=2) + "\n")
        print(data.digest(OUT))
        return
    data.need(data.digest(OUT) == PIN)
    out = json.loads(OUT.read_bytes())
    verify(out)
    if args.replay:
        data.need(collect(args.cache) == out)
    print("Weekly controls verified")


if __name__ == "__main__":
    main()
