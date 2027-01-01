"""Independent accounting for the physical holdback follow-up to the replay."""

import json
import sys
from collections import Counter

from . import catch_renew_gather_lag_capture as capture
from .catch_renew_gather import MS, check, design, digest, plan, same, wave

PINS = {
    "first": "473f0d654e0d50f5314f034d82e84e037965dd2b92f71b14e57aa82edf49979d",
    "repeat": "6229cd14a755d40fe70f9e1f5fb99a2ae2e157bb52e4b9e1ffa9914ff210366d",
}
OUT = capture.path("first").with_name("catch-renew-gather-lag.json")
METHODS = ("early", "patch", "ahead")


def load(mode):
    raw = capture.path(mode).read_bytes()
    check(digest(raw) == PINS[mode], "capture")
    document = json.loads(raw)
    same(document["sources"], capture.sources(), "sources")
    same(document["mode"], mode, "store")
    return document["shop"]


def trial(row, rep, stats, oracle):
    scene, fmt, method = row["scene"], row["format"], row["method"]
    added = int(scene == "add")
    first, last = ("plain", "risk")[:: 1 if added else -1]
    page = row["sale"]
    start = wave.catalog(page, first, 2) * MS
    arrival = start + 910 * MS
    cutoff = start + 1000 * MS
    check(
        row["enrolled"] <= row["revoked"] <= page["ready"] < start // MS
        and start <= row["since"] <= row["ready"] < cutoff,
        "enrollment",
    )
    same(row["bytes"], plan.feed.read(page, fmt, True)[2], "feed")
    waiting = [k for k in design.schedule(scene, rep) if k != "OW-G"]
    same(row["waiting"], waiting, "revoke")
    valid = {k for k in waiting if (oracle[last][k] or 100001) <= 100000}
    second = set(waiting[31:]) & valid
    counts = Counter(
        targets=len(valid),
        secondTargets=len(second),
        secondFaces=len(second.intersection(plan.FACES)),
    )
    q, u = row["calls"]
    keys = list(plan.SKUS)
    short = list(design.CHANGES)
    latest = short if method != "early" else keys
    before, signal, notice = row["change"]
    recorded = row["pauses"]
    changed = recorded["changed"]
    answered = recorded["answered"]
    same(recorded["initial"], q["end"], "initial")
    same(
        notice,
        {
            "began": notice["began"],
            "at": notice["at"],
            "version": 2,
            "changes": short,
            "held": added,
            "fee": added,
        },
        "signal",
    )
    check(
        row["ready"] <= q["start"] < q["end"] <= before and before >= start + 260 * MS,
        "initial read",
    )
    check(
        before // MS <= notice["began"] <= notice["at"] <= changed // MS
        and changed < arrival
        and changed + 400 * MS <= signal,
        "hold signal",
    )
    check(
        signal <= u["start"] < answered
        and u["start"] // MS <= u["result"]["at"] <= answered // MS
        and answered + 50 * MS <= u["end"] < start + 2000 * MS,
        "hold answer",
    )
    initial = wave.probe(q, ("full", keys), first, stats, counts)
    current = wave.probe({**u, "end": answered}, ("full", latest), last, stats, counts)
    same(initial, oracle[first], "first")
    same(initial | current, oracle[last], "updated")
    times = {
        "signal": signal - start,
        "noticeLag": signal - changed,
        "answerLag": u["end"] - answered,
        "refresh": u["end"] - u["start"],
        "received": u["end"] - start,
    }
    batches = row["batches"]
    check(1 <= len(batches) <= 2, "batches")
    prev = q["end"]
    decisions = row["decisions"]
    passed = []
    shown = []
    used = []
    for index, (pick, chunk) in enumerate(batches):
        if not index:
            same(chunk, waiting[:31], "initial group")
            check(prev <= pick < arrival, "first pick")
            prev = pick
        else:
            same(chunk, waiting[31:], "late group")
            check(arrival <= pick < cutoff, "late pick")
            if method == "patch":
                check(prev <= pick <= u["start"], "demand")
            else:
                check(prev <= u["start"] < u["end"] <= pick, "preload")
            prev = max(u["end"], pick)
        for k in chunk:
            if k not in decisions:
                check(row["finish"] >= cutoff and prev >= cutoff - 5 * MS, "truncated")
                continue
            a, b, good, i = decisions[k]
            check(prev <= a < cutoff and a <= b, "decision clock")
            same(i, int(index and k in latest), "provenance")
            same(good, k in valid, "verdict")
            used.append(k)
            prev = b
            if good and b < cutoff:
                passed.append(k)
            if k in row["issued"]:
                t, stop, tag = row["issued"][k]
                check(
                    k in plan.FACES
                    and k in passed
                    and prev <= t <= stop
                    and t < cutoff + MS
                    and tag > 0,
                    "pixel time",
                )
                shown.append(k)
                prev = stop
            elif good and k in plan.FACES:
                check(b >= cutoff - MS, "unsent")
        if not index:
            check(prev <= u["start"], "interleaving")
    if len(batches) == 1:
        check(method != "patch" and u["end"] >= cutoff - MS, "no late batch")
    check(
        row["finish"] >= max(prev, u["end"])
        and (len(used) == 63 or row["finish"] >= cutoff),
        "finish",
    )
    same(used, waiting[: len(used)], "prefix")
    same(used, list(decisions), "consumed")
    same(shown, list(row["issued"]), "issued")
    seen = wave.visible(row, start, valid, counts)
    check(not counts["lateFrames"], "late pixels")
    # Stop a run on any unclassified sample, even a single transition frame.
    strict = []
    for i, k in enumerate(plan.FACES):
        onset = last_seen = None
        for frame in row["frames"]:
            t, label = frame[i]
            if label != k:
                onset = None
                continue
            if onset is None or t - last_seen > 100 * MS:
                onset = t
            last_seen = t
            if t - onset >= 500 * MS and k in valid:
                strict.append(k)
                break
    same(strict, seen, "uninterrupted display")
    counts.update(
        confirmed=len(passed),
        second=len(second.intersection(passed)),
        secondShown=len(second.intersection(seen)),
    )
    return {"counts": dict(counts), "seen": seen, "passed": passed, "timingNs": times}


def audit(shop, rep):
    wave.wc.validate_install(shop)
    wave.screens(shop)
    step = -1 if rep else 1
    stats = iter(shop["metrics"])
    wave.probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    carts = Counter()
    oracle = {}
    same(list(shop["bench"]), ["plain", "risk"][::step], "guest order")
    for scene, row in shop["bench"].items():
        page = row["sale"]
        end = wave.catalog(page, scene, 30) + 30000
        prev = page["ready"] * MS
        oracle[scene] = {}
        for q, k in zip(row["cart"], plan.SKUS[::step], strict=True):
            check(prev <= q["start"] < q["end"] < end * MS, "guest timing")
            oracle[scene].update(wave.probe(q, ("cart", [k]), scene, stats, carts))
            prev = q["end"]
    cases = {}
    matrix = [
        (s, f, m) for s in ("add", "remove") for f in ("html", "json") for m in METHODS
    ]
    for r, combo in zip(shop["trials"], matrix[::step], strict=True):
        same([r["scene"], r["format"], r["method"]], list(combo), "condition")
        cases["-".join(combo)] = trial(r, rep, stats, oracle)
    check(next(stats, None) is None, "metrics")
    return {"carts": dict(carts), "cases": cases}


def compute():
    runs = [audit(load(k), bool(i)) for i, k in enumerate(PINS)]
    results = {}
    for m in METHODS:
        cs = [
            r["counts"]
            for run in runs
            for k, r in run["cases"].items()
            if k.endswith("-" + m)
        ]
        c = sum(map(Counter, cs), Counter())
        c["maxGapNs"] = max(r["maxGapNs"] for r in cs)
        results[m] = dict(c)
    return {"runs": runs, "results": results}


def main():
    doc = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as file:
            json.dump(doc, file, sort_keys=True, indent=2)
    same(json.loads(OUT.read_bytes()), doc, "summary")
    print(doc["results"])


if __name__ == "__main__":
    main()
