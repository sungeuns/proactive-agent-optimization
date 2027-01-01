"""Bound supplementary price publication by feasible private limits and seven-day age."""

import argparse
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from . import catch_renew_bank_limit as lab

src, need = lab.src, lab.need
PLAN = src.ROOT / "research/catch-renew-bank-limit-sparse-plan.ko.md"
PLAN_HASH = "8482ab87769ed39b19edf319e682eaa221e0431592bd6549d4610fc4f362fdee"
RESULT = src.ROOT / "results/measured/catch-renew-bank-limit-sparse.json"
PIN = "e462f416d753387e1afd0b5698ddae51071bd41515e0800bd8753bf5f1d4b905"
ARMS = ("age", "range")


def merge(parts):
    merged = []
    for a, b in sorted(parts):
        if merged and merged[-1][1] >= a:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def route(prices):
    """Emit price pairs on every drop. Additional rows contain only today's price."""
    prior = 0
    last, until = -7, -1
    recent, carry = [], []
    for i, value in enumerate(prices):
        if value <= 0:
            continue
        drop = prior > value
        age = drop or until >= 0
        if i >= until:
            until = -1
        if drop and i - last <= 6:
            until = i + 7
        if age:
            last = i

        recent = [(d, windows) for d, windows in recent if i - d <= 6]
        # The first observation on or after expiry can still trigger a check.
        live = [(expiry, max(lo, value), hi) for expiry, lo, hi in carry if value < hi]
        carry = [(e, a, b) for e, a, b in live if i < e]
        possible = [(a, b) for _, a, b in live]
        if drop:
            overlaps = [
                (max(a, value), min(b, prior))
                for _, spans in recent
                for a, b in spans
                if a < prior and b > value
            ]
            carry.extend((i + 7, a, b) for a, b in merge(overlaps))
            possible.append((value, prior))
        if possible:
            need(age)
            recent.append((i, merge(possible)))
        yield i, value, prior if drop else 0, age, bool(possible)
        prior = value


def report(panel, dates):
    emissions = {name: Counter(messages=0, bytes=0) for name in ARMS}
    scores = {
        tag: {name: Counter(hit=0, plus=0, minus=0, paid=0) for name in ARMS}
        for tag in ("ok", "late")
    }
    for key, prices in panel.items():
        w = lab.earlier.prepare(key, prices, dates)
        if w is None:
            continue
        rows = []
        for absolute, value, previous, age, sparse in route(prices[: w.prefix + w.end]):
            if absolute < w.prefix:
                continue
            rows.append((absolute - w.prefix, value, previous, age, sparse))
            if not age:
                continue
            fields = (
                (*key, dates[absolute], previous, value)
                if previous
                else (*key, dates[absolute], value)
            )
            cost = lab.earlier.wire(*fields)
            for name in ARMS if sparse else ("age",):
                emissions[name]["messages"] += 1
                emissions[name]["bytes"] += cost
        full = w.prices[: w.end]
        for lag, tag in enumerate(("ok", "late")):
            every = lab.decisions(rows, full, w.budget, "daily", lag)
            base = lab.earlier.score(w, every)[0]
            for name, flag in (("age", "limited"), ("range", "pulse")):
                paid = lab.decisions(rows, full, w.budget, flag, lag)
                need(
                    len(paid) == w.end // 7
                    and all(i == d // 7 for i, d in enumerate(paid))
                )
                if not lag:
                    need(paid == every)
                hits = lab.earlier.score(w, paid)[0]
                scores[tag][name].update(
                    hit=hits.bit_count(),
                    plus=(hits & ~base).bit_count(),
                    minus=(base & ~hits).bit_count(),
                    paid=len(paid),
                )
    return {"traffic": emissions, "runs": scores}


def collect(cache):
    out = {"plan": src.digest(PLAN)}
    for q, m in (("q2", 4), ("q3", 7)):
        panel, meta = src.read(cache, m)
        dates = [
            int((date(2024, m, 1) + timedelta(days=i)).strftime("%Y%m%d"))
            for i in range(meta["days"])
        ]
        out[q] = {"meta": meta, **report(panel, dates)}
        del panel
    return json.loads(json.dumps(out))


def verify(out):
    need(src.digest(lab.RESULT) == lab.PIN)
    base = json.loads(lab.RESULT.read_bytes())
    lab.verify(base)
    need(out["plan"] == src.digest(PLAN) == PLAN_HASH)
    for q in ("q2", "q3"):
        part, ref = out[q], base[q]
        need(part["meta"] == ref["meta"] and set(part["traffic"]) == set(ARMS))
        for row in part["traffic"].values():
            lab.nonnegative(row, ("bytes", "messages"))
        for k in ("bytes", "messages"):
            need(
                ref["traffic"]["pair"][k]
                <= part["traffic"]["range"][k]
                <= part["traffic"]["age"][k]
                <= ref["traffic"]["daily"][k]
            )
        need(set(part["runs"]) == {"ok", "late"})
        for tag, rows in part["runs"].items():
            need(set(rows) == set(ARMS))
            for row in rows.values():
                lab.nonnegative(row, ("hit", "plus", "minus", "paid"))
                every = ref["runs"][tag]["daily"]["hit"]
                need(row["paid"] == ref["counts"]["blocks"])
                need(row["hit"] == every + row["plus"] - row["minus"])
                need(row["hit"] <= ref["counts"]["maximum"])
                need(row["plus"] <= row["hit"] and row["minus"] <= every)
                if tag == "ok":
                    need(row["plus"] == row["minus"] == 0)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=src.CACHE)
    p.add_argument("--write", action="store_true")
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.write:
        out = collect(args.cache)
        verify(out)
        RESULT.write_text(json.dumps(out, sort_keys=True, indent=2) + "\n")
        print(src.digest(RESULT))
        return
    need(src.digest(RESULT) == PIN)
    out = json.loads(RESULT.read_bytes())
    verify(out)
    if args.replay:
        need(out == collect(args.cache))
    print("Seven-day and private-range spillover feeds verified")


if __name__ == "__main__":
    main()
