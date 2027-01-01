"""Only grant quote capacity on a slot the current-price controller could use."""

import argparse
import json
from collections import deque
from pathlib import Path

from . import catch_renew_stream as stream
from .catch_renew_stream import PERIODS, bank, digest, need

PLAN = bank.ROOT / "research/catch-renew-stream-shadow-plan.ko.md"
PLAN_HASH = "42a6088cf9bb1abdc6780e43cbcda4b966bcce8f9086034496ed52de76331b3e"
OUT = bank.ROOT / "results/measured/catch-renew-stream-shadow.json"
PIN = "1037f815418fed23f6b887613b8cb83e85b16cd8272116969959c7ffd0fad0cb"
MODES = {"limited": 1, "week": None, "slot": 0}
KEYS = (
    "baseline",
    "attempts",
    "used",
    "gained",
    "lost",
    "early",
    "late",
    "over",
    "over_days",
    "peak",
    "above_peak",
    "short_hit",
    "short_base",
    "expired",
    "unused",
)


def replay(days, servers, mode, protect, *, trace=None, end_day=91):
    need(mode in MODES and servers in (1, 2))
    extra = MODES[mode]
    tokens = deque()
    baseline = attempts = used = gained = lost = early = late = over = over_days = (
        peak
    ) = above_peak = short_hit = short_base = expired = 0
    for d, signals in days:
        while tokens and tokens[0] + 7 < d:
            tokens.popleft()
            expired += 1
        requested = []
        wanted = []
        reference = {}
        actual = {}
        visits = spent = i = t = 0
        while i < len(signals) or requested or wanted:
            if not requested and not wanted:
                t = signals[i][0]
            while i < len(signals) and signals[i][0] == t:
                at, due, sku, ask, target = signals[i]
                i += 1
                if ask:
                    requested.append((due, at, sku, target))
                if target:
                    wanted.append((due, at, sku))
            # The reference orders by public fields only, with unique SKUs per store/day.
            requested = sorted(job for job in requested if job[0] > t)
            selected = requested[:servers]
            del requested[:servers]
            visits += len(selected)
            tokens.extend([d] * len(selected))
            reserved = set()
            for due, at, sku, hit in selected:
                if hit:
                    reference[sku] = t
                    short_base += int(due == at + 1)
                    reserved.add(sku)
            wanted = [job for job in wanted if job[0] > t]
            if protect and reserved:
                wanted.sort(key=lambda job: (job[2] not in reserved, job))
            else:
                wanted.sort()
            count = min(servers, len(tokens), len(wanted))
            if extra is not None:
                count = min(count, visits + extra - spent)
            for due, at, sku in wanted[:count]:
                actual[sku] = t
                short_hit += int(due == at + 1)
                tokens.popleft()
            if trace is not None:
                trace.append(
                    (
                        d,
                        t,
                        tuple(job[2] for job in selected),
                        tuple(job[2] for job in wanted[:count]),
                    )
                )
            del wanted[:count]
            spent += count
            if mode == "slot":
                expired += len(tokens)
                tokens.clear()
            t += 1
        attempts += visits
        used += spent
        baseline += len(reference)
        gained += len(actual.keys() - reference.keys())
        lost += len(reference.keys() - actual.keys())
        for key in reference.keys() & actual.keys():
            early += int(actual[key] < reference[key])
            late += int(actual[key] > reference[key])
        over += max(0, spent - visits)
        over_days += int(spent > visits)
        peak = max(peak, spent)
        above_peak = max(above_peak, spent - visits)
    while tokens and tokens[0] + 7 < end_day:
        tokens.popleft()
        expired += 1
    return dict(
        zip(
            KEYS,
            (
                baseline,
                attempts,
                used,
                gained,
                lost,
                early,
                late,
                over,
                over_days,
                peak,
                above_peak,
                short_hit,
                short_base,
                expired,
                len(tokens),
            ),
            strict=True,
        )
    )


def arms():
    for servers in (1, 2):
        for mode in MODES:
            for protect in (True, False):
                if mode == "slot" and not protect:
                    continue
                name = "preserve" if protect else "deadline"
                yield f"{servers}/{mode}/{name}", servers, mode, protect


def merge(rows):
    out = dict.fromkeys(KEYS, 0)
    for r in rows:
        for k, v in r.items():
            out[k] = max(out[k], v) if k in ("peak", "above_peak") else out[k] + v
    return out


def quarter(cache, period):
    ref = stream.pool.trial.base()[period]
    panel, dates, meta, daily = bank.read(cache, int(period[:4]), int(period[-1]))
    need(meta == ref["meta"] and daily == ref["daily"])
    stores, counts = stream.collect(
        panel, dates, set(stream.pool.trial.verified()["wait"])
    )
    del panel
    agendas = [stream.prepare(s, "serial") for s in stores.values()]
    rows = {
        k: merge(replay(d, t, m, p, end_day=len(dates) - 1) for d in agendas)
        for k, t, m, p in arms()
    }
    data = {"counts": counts, "rows": rows}
    validate(data, stream.verified()["data"][period])
    return data


def validate(data, previous):
    rows = data["rows"]
    n = data["counts"]
    need(n == previous["counts"] and set(rows) == {k for k, *_ in arms()})
    for name, t, m, p in arms():
        r = rows[name]
        base = rows[f"{t}/slot/preserve"]
        need(set(r) == set(KEYS) and all(type(v) is int and v >= 0 for v in r.values()))
        need(all(r[k] == base[k] for k in ("baseline", "attempts", "short_base")))
        need(r["baseline"] <= n["hits"] and r["attempts"] <= n["learned"])
        need(r["used"] == r["baseline"] + r["gained"] - r["lost"] <= n["episodes"])
        need(r["used"] + r["expired"] + r["unused"] == r["attempts"])
        need(r["early"] + r["late"] + r["lost"] <= r["baseline"] <= r["attempts"])
        need(r["short_hit"] <= r["used"] and r["short_base"] <= r["baseline"])
        need(r["over_days"] <= r["over"] <= r["used"])
        if p:
            need(r["lost"] == r["late"] == 0)
        if m == "limited":
            need(r["above_peak"] <= 1 and r["over"] == r["over_days"])
        if m == "slot":
            need(r["above_peak"] == r["over"] == r["unused"] == 0)


def audit(doc):
    need(doc["source"] == stream.PIN and doc["plan"] == PLAN_HASH == digest(PLAN))
    need(set(doc["data"]) == set(PERIODS))
    previous = stream.verified()["data"]
    for k, v in doc["data"].items():
        validate(v, previous[k])


def verified():
    need(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    audit(doc)
    return doc


def summary(doc, periods=PERIODS[1:]):
    return {k: merge(doc["data"][p]["rows"][k] for p in periods) for k, *_ in arms()}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--replay", action="store_true")
    p.add_argument("--cache", type=Path, default=bank.CACHE)
    args = p.parse_args()
    doc = verified()
    if args.replay:
        for period in PERIODS:
            need(quarter(args.cache, period) == doc["data"][period])
    print(summary(doc)["1/limited/preserve"])


if __name__ == "__main__":
    main()
