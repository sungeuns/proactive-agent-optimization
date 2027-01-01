"""Reconstruct anonymous scheduled confirmations and compare to separate guest carts."""

import json
import sys
from collections import Counter

from . import catch_renew_gather_capture as capture
from . import catch_renew_gather_cases as design
from . import catch_renew_wave as wave
from .catch_renew_wave import MS, check, digest, plan, same

PINS = {
    "first": "50cbc3929c1fb82f9b53c11fcf76127eb7fef7e054d9d9702777c4fe76b1224d",
    "repeat": "8db01d2317eaa6a187b66dab2c089fdeba183f302e13a5c07681144e90532797",
}
OUT = capture.path("first").with_name("catch-renew-gather.json")


def load(mode):
    raw = capture.path(mode).read_bytes()
    check(digest(raw) == PINS[mode], "capture hash")
    packet = json.loads(raw)
    same(packet["mode"], mode, "mode")
    same(packet["sources"], capture.sources(), "frozen inputs")
    return packet["shop"]


def event(record, scene, start):
    if scene == "spread":
        same(record, None, "no changes")
        return None
    begin, end, notice = record
    check(start + 260 * MS <= begin <= end < start + 910 * MS, "notice delivery")
    check(begin // MS <= notice["began"] <= notice["at"] <= end // MS, "store change")
    on = int(scene == "add")
    same(
        notice,
        {
            "began": notice["began"],
            "at": notice["at"],
            "version": 2,
            "changes": list(design.CHANGES),
            "held": on,
            "fee": on,
        },
        "event",
    )
    return end


def trial(row, rep, stats, oracle):
    scene, fmt, method = row["scene"], row["format"], row["method"]
    first = "risk" if scene == "remove" else "plain"
    last = "risk" if scene == "add" else "plain"
    page = row["sale"]
    start = wave.catalog(page, first, 2) * MS
    cutoff = start + 1000 * MS
    check(
        row["enrolled"] <= row["revoked"] <= page["ready"] < start // MS
        and start <= row["since"] <= row["ready"] < cutoff,
        "watch clock",
    )
    same(row["bytes"], plan.feed.read(page, fmt, True)[2], "feed")
    arrived = {
        k: start + t * MS for k, t in design.schedule(scene, rep).items() if k != "OW-G"
    }
    waiting = list(arrived)
    same(row["waiting"], waiting, "preferences")
    valid = {k for k in waiting if (oracle[last][k] or 100001) <= 100000}
    counts = Counter(targets=len(valid), priceBytes=row["bytes"])
    notification = event(row["change"], scene, start)
    if notification:
        counts["noticeNs"] = notification - start
    calls = iter(enumerate(row["calls"]))
    prev = row["ready"]
    cache = {}

    def query(keys, phase):
        nonlocal prev
        i, q = next(calls)
        check(prev <= q["start"] < q["end"] < start + 2000 * MS, "lookup time")
        if notification and set(keys).intersection(design.CHANGES):
            check(
                (
                    q["end"] <= row["change"][0]
                    if phase == first
                    else q["start"] >= notification
                ),
                "update overlap",
            )
        for k, v in wave.probe(q, ("full", keys), phase, stats, counts).items():
            same(v, oracle[phase][k], "guest cart")
            cache[k] = (i, v)
        prev = q["end"]

    board = method == "board" or method in design.EXTRA
    if board:
        query(list(plan.SKUS), first)
    processed = []
    sent = []
    successes = []
    refreshed = False
    for pick, chunk in row["batches"]:
        late = arrived[waiting[0]] > start and scene != "spread"
        refresh = late and not refreshed and method in design.EXTRA
        if refresh and method == "early":
            query(list(plan.SKUS), last)
            refreshed = True
        check(
            prev <= pick < cutoff
            and pick >= arrived[waiting[0]] + (60 * MS if method == "wait" else 0),
            "pick time",
        )
        ready = [k for k in waiting if arrived[k] <= pick]
        check(bool(ready), "empty request")
        same(chunk, ready[:1] if method == "one" else ready, "batch")
        del waiting[: len(chunk)]
        prev = pick
        if not board:
            query(chunk, last if late else first)
        elif refresh and not refreshed:
            query(list(plan.SKUS) if method == "full" else list(design.CHANGES), last)
            refreshed = True
        for k in chunk:
            i, total = cache[k]
            if k not in row["decisions"]:
                check(
                    row["finish"] >= cutoff and prev >= cutoff - 5 * MS,
                    "missing decision",
                )
                continue
            a, b, good, index = row["decisions"][k]
            check(prev <= a < cutoff and a <= b, "clock")
            same(index, i, "version")
            same(good, total == wave.unit(k) + 4000, "confirmation")
            prev = b
            processed.append(k)
            if good:
                if b >= cutoff:
                    counts["afterCutoff"] += 1
                elif k in valid:
                    successes.append(k)
                else:
                    counts["wrong"] += 1
            if k in row["issued"]:
                t, u, tag = row["issued"][k]
                check(
                    good
                    and k in plan.FACES
                    and prev <= t <= u
                    and t < cutoff + MS
                    and tag > 0,
                    "display",
                )
                prev = u
                sent.append(k)
            elif good and k in plan.FACES:
                check(b >= cutoff - MS, "missing display")
    same(processed, list(row["decisions"]), "decisions")
    same(sent, list(row["issued"]), "sent")
    check(
        next(calls, None) is None
        and prev <= row["finish"]
        and (len(processed) == 63 or row["finish"] >= cutoff),
        "termination",
    )
    seen = wave.visible(row, start, valid, counts)
    check(not counts["lateFrames"] and not counts["unknown"], "screen evidence")
    counts.update(
        confirmed=len(successes), issued=len(sent), finishNs=row["finish"] - start
    )
    if notification:
        targets = {k for k in valid if arrived[k] > start}
        counts.update(
            secondTargets=len(targets),
            second=len(targets.intersection(successes)),
            secondFaces=len(targets.intersection(plan.FACES)),
            secondShown=len(targets.intersection(seen)),
        )
    return {"counts": dict(counts), "seen": seen, "confirmed": successes}


def audit(shop, rep):
    wave.wc.validate_install(shop)
    wave.screens(shop)
    ids = shop["expanded"]
    same(list(ids), list(plan.SKUS), "keys")
    check(
        len(set(ids.values())) == 64
        and all(ids[k] == n for k, n in shop["ids"].items()),
        "ids",
    )
    stats = iter(shop["metrics"])
    wave.probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    step = -1 if rep else 1
    same(list(shop["bench"]), ["plain", "risk"][::step], "order")
    carts = Counter()
    oracle = {}
    for scene, record in shop["bench"].items():
        end = wave.catalog(record["sale"], scene, 30) + 30000
        prev = record["sale"]["ready"] * MS
        oracle[scene] = {}
        for q, k in zip(record["cart"], plan.SKUS[::step], strict=True):
            check(prev <= q["start"] < q["end"] < end * MS, "guest timing")
            oracle[scene].update(wave.probe(q, ("cart", [k]), scene, stats, carts))
            prev = q["end"]
    results = {}
    for row, combo in zip(shop["trials"], design.matrix(rep), strict=True):
        same([row["scene"], row["format"], row["method"]], list(combo), "design")
        results["-".join(combo)] = trial(row, rep, stats, oracle)
    check(next(stats, None) is None, "orphan metrics")
    return {"carts": dict(carts), "cases": results}


def compute():
    runs = [audit(load(m), bool(i)) for i, m in enumerate(PINS)]
    outcomes = {}
    for key in runs[0]["cases"]:
        rows = [run["cases"][key]["counts"] for run in runs]
        c = sum(map(Counter, rows), Counter())
        c["maxGapNs"] = max(r["maxGapNs"] for r in rows)
        outcomes[key] = dict(c)
    return {"outcomes": outcomes, "runs": runs}


def main():
    doc = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as file:
            json.dump(doc, file, indent=2, sort_keys=True)
    same(json.loads(OUT.read_bytes()), doc, "report")
    for key, r in doc["outcomes"].items():
        print(key, r["confirmed"], r["visible"], r.get("falseDisplay", 0))


if __name__ == "__main__":
    main()
