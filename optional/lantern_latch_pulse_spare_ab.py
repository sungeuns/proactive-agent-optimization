"""Independent eight-attempt check and paired representation controls."""

import argparse
import gzip
import json
import re

from tools.sale_times import require, unique

from . import lantern_latch_pulse_spare_field as f

q, schedule, policy = f.q, f.schedule, f.policy
STEM = f.STEM + "-ab"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "5815c2d6eccde16e7ea486f15fc8b526743e95c571da1d5b6a5205ceb8b746a5"
FILE = q.BASE / f"{STEM}.json"
PIN = "0d69c672ab496a53e055311dc71ced96a6e933e93babb8d1564a7b6b7152c357"
PANELS = {
    "nov25": (
        "2025-11",
        "16089a963e06fd0c56ad794a00e776ee8007fefe3eb8221cfab424acb9fb6d72",
        30,
    ),
    "dec25": (
        "2025-12",
        "f52e21f2ad34bd9fa00380c7fc7fa1ba132f3b24f4a4cc17765f9252cd2a35de",
        31,
    ),
}
CREDIT = f.CREDIT | {
    "sha256": {m: h for m, h, _ in PANELS.values()},
    "changes": "Paired replay of alternative price tables, simulated checks and missing signals. No purchase or user activity.",
}
TIMINGS = ("all", "tenth", "burst")
EVIDENCE = ("current", "pair", "union")
FORMATS = ("html", "json")
FIELDS = (*policy.METRICS, "bytes", "with64", "signal_bytes")
FIXED = tuple(f"{arm}{b}" for b in range(16) for arm in ("spread", "fixed"))
COUNTS = ("groups", "episodes", "oracle_found", "signals")
ARMS = (
    "first",
    "learned",
    *FIXED,
    *[
        f"{mask}_{kind}_{fmt}"
        for mask in TIMINGS
        for kind in EVIDENCE
        for fmt in FORMATS
    ],
)


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {k: dict.fromkeys(FIELDS, 0) for k in ARMS}
    }


def table(t, now, previous):
    # Only fixed-schema bytes created below can reach the parser. ID = row index.
    columns = (previous, now) if previous else (now,)
    prices = list(map(list, zip(*columns, strict=True)))
    markup = (
        f"<table><caption>{t}</caption>"
        + "".join(
            "<tr>" + "".join(f"<td>{v}</td>" for v in row) + "</tr>" for row in prices
        )
        + "</table>"
    )
    bodies = (markup.encode(), json.dumps([t, prices], separators=(",", ":")).encode())
    for fmt, body in zip(FORMATS, bodies, strict=True):
        if fmt == "html":
            rev = int(
                re.fullmatch(
                    rb"<table><caption>([0-9]+)</caption>(?:<tr>(?:<td>[0-9]+</td>)+</tr>){10}</table>",
                    body,
                )[1]
            )
            decoded = [
                [int(price) for price in re.findall(rb"<td>([0-9]+)</td>", line)]
                for line in re.findall(rb"<tr>(.*?)</tr>", body)
            ]
        else:
            rev, decoded = json.loads(body)
        require(rev == t and decoded == prices)
        cols = tuple(zip(*decoded, strict=True))
        yield fmt, cols, 16 + min(len(body), len(gzip.compress(body, 6, mtime=0)))


def tries(frames, initial, caps, kind, mask, model):
    last = initial
    attempts = []
    for t in policy.TICKS:
        if t in mask:
            continue
        now = frames[t][-1]
        ref = last if kind == "current" else frames[t][0]
        hits = tuple(
            i
            for i, c in enumerate(caps)
            if now[i] <= c and (ref[i] > c or (kind == "union" and last[i] > c))
        )
        if hits and schedule.choose(model, t, 8 - len(attempts), now, caps, hits):
            attempts.append(t)
        last = now
    return tuple(attempts)


def add(result, c, label, times, meter, cache, size=0, signals=0):
    if times not in cache:
        cache[times] = meter.cost(times, ())
    row = cache[times]
    require(row["found"] >= len(c.base))
    f.add(result["arms"][label], row)
    f.add(
        result["arms"][label],
        {"signal_bytes": size, "bytes": size, "with64": size + 64 * signals},
    )


def score(result, rows, caps, index, model):
    c = policy.Catalog(rows, caps)
    meter = f.Meter(c)
    cache = {}
    f.add(
        result,
        {
            "groups": 1,
            "episodes": len(c.ends),
            "oracle_found": c.upper(8, ()),
            "signals": meter.signals,
        },
    )
    for arm in ("spread", "fixed"):
        for b in range(16):
            add(result, c, f"{arm}{b}", c.trace(arm, model, b, ()), meter, cache)
    for arm in ("first", "learned"):
        add(
            result,
            c,
            arm,
            c.trace(arm, model, 8, ()),
            meter,
            cache,
            meter.drop,
            meter.signals,
        )
    masks = {"all": (), "tenth": policy.TICKS[index % 10 :: 10], "burst": range(10, 15)}
    for include in (False, True):
        frames = {fmt: {} for fmt in FORMATS}
        sizes = dict.fromkeys(FORMATS, 0)
        for t in policy.TICKS:
            for fmt, cols, size in table(
                t, rows[t - 1], rows[t - 2] if include else None
            ):
                frames[fmt][t] = cols
                sizes[fmt] += size
        for kind in ("pair", "union") if include else ("current",):
            for name, mask in masks.items():
                plans = {
                    fmt: tries(frames[fmt], rows[4], caps, kind, mask, model)
                    for fmt in FORMATS
                }
                require(plans["html"] == plans["json"])
                if name == "all":
                    require(plans["html"] == c.trace("learned", model, 8, ()))
                for fmt, times in plans.items():
                    add(
                        result,
                        c,
                        f"{name}_{kind}_{fmt}",
                        times,
                        meter,
                        cache,
                        sizes[fmt],
                        20,
                    )


def measure():
    require(PLAN_SHA == q.digest(PLAN.read_bytes()))
    model = f.read()["model"]
    doc = {"plan": PLAN_SHA, "credit": CREDIT, "model": f.PIN, "panels": {}}
    for name, source in PANELS.items():
        support, samples = f.blocks(*source)
        result = blank()
        for index, (rows, caps) in enumerate(samples):
            score(result, rows, caps, index, model)
        doc["panels"][name] = {"support": support, "result": result}
    check(doc)
    return doc


def totals(doc, keys=tuple(PANELS)):
    result = blank()
    for key in keys:
        panel = doc["panels"][key]["result"]
        f.add(result, {k: panel[k] for k in COUNTS})
        for name, arm in panel["arms"].items():
            f.add(result["arms"][name], arm)
    return result


def matched(result, metric="bytes"):
    arms = result["arms"]
    limit = arms["learned"][metric]
    return min(
        (arms[k]["missed"], arms[k][metric], k)
        for k in FIXED
        if arms[k][metric] <= limit
    )


def check(doc):
    require(doc["plan"] == PLAN_SHA == q.digest(PLAN.read_bytes()))
    require(
        doc["credit"] == CREDIT
        and doc["model"] == f.PIN
        and doc["panels"].keys() == PANELS.keys()
    )
    for name, data in doc["panels"].items():
        r = data["result"]
        n = r["groups"]
        require(r.keys() == blank().keys() and n == data["support"]["groups"] > 0)
        require(data["support"]["ticks"] == PANELS[name][2])
        require(all(type(r[k]) is int and r[k] >= 0 for k in COUNTS))
        arms = r["arms"]
        require(arms.keys() == set(ARMS))
        require(
            arms["fixed0"] == arms["spread0"] and arms["fixed15"] == arms["spread15"]
        )
        require(arms["fixed15"]["missed"] == 0 and r["oracle_found"] <= r["episodes"])
        for label, row in arms.items():
            require(
                row.keys() == set(FIELDS)
                and all(type(v) is int and v >= 0 for v in row.values())
            )
            require(
                arms["fixed0"]["found"] <= row["found"] == r["episodes"] - row["missed"]
            )
            require(row["early"] <= row["found"] and row["failures"] == 0)
            if label in FIXED:
                signals = 0
                require(
                    row["signal_bytes"] == 0
                    and row["attempts"] == int(re.search(r"[0-9]+", label)[0]) * n
                )
            else:
                signals = r["signals"] if label in ("first", "learned") else 20 * n
                require(row["attempts"] <= 8 * n and row["found"] <= r["oracle_found"])
            require(
                row["with64"] == row["bytes"] + 64 * (5 * n + row["attempts"] + signals)
            )
        for timing in TIMINGS:
            for kind in EVIDENCE:
                left, right = (arms[f"{timing}_{kind}_{fmt}"] for fmt in FORMATS)
                for k in policy.METRICS:
                    require(left[k] == right[k])
                    if timing == "all":
                        require(left[k] == arms["learned"][k])


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = read()
    if parser.parse_args().replay:
        require(measure() == doc)
    result = totals(doc)
    print(
        result["episodes"],
        result["arms"]["learned"]["missed"],
        matched(result),
        matched(result, "with64"),
    )
