"""Independent cart, publishing and pixel accounting for the distinct-item trial."""

import base64
import json
import sys
import zlib
from collections import Counter
from datetime import datetime

from . import catch_renew_crossing_woo as wc
from . import catch_renew_wave_capture as capture
from . import catch_renew_wave_cases as plan
from .catch_renew_shelfstart_woo import check, digest, same

PINS = {
    "first": "b7ca70113ab755b074f464309c7b80f2b530d691753de5ef33e9b7ba93473881",
    "repeat": "d3394650600adbd5216508917072c4480afb472670fce875ee0645369510fb52",
}
OUT = capture.path("first").with_name("catch-renew-wave.json")
MS = 1000000


def load(mode):
    raw = capture.path(mode).read_bytes()
    check(digest(raw) == PINS[mode], "capture hash")
    packet = json.loads(raw)
    same(packet["mode"], mode, "store")
    same(packet["sources"], capture.sources(), "sources")
    return packet["shop"]


def unit(sku):
    return 96000 if sku[3:].isalpha() else 95000 + (int(sku[3:]) * 31) % 1001


def truth(scene, k):
    if scene == "risk" and k == "OW-C":
        return None
    return unit(k) + 4000 + int(scene == "risk" and k == "OW-F")


def catalog(page, scene, duration):
    start = page["base"] * 1000
    same(page["state"]["counts"], [2, 2, int(scene == "risk")], "hold")
    check(page["state"]["at"] <= page["ready"] < start, "catalog stamp")
    same(list(page["catalog"]), list(plan.SKUS), "64 SKU")
    for k, r in page["catalog"].items():
        off = r["offer"]
        when = datetime.fromisoformat(off["validThrough"].replace("Z", "+00:00"))
        check(
            when.tzinfo
            and when.timestamp() * 1000 == r["until"] == start + duration * 1000
            and int(off["price"]) == r["unit"] == unit(k),
            "price and expiry",
        )
    return start


def method_keys(keys, method):
    if method == "cart":
        return [("cart", [k]) for k in keys]
    public = method not in ("blind", "repair")
    private = [k for k in keys if method == "repair" and k in ("OW-C", "OW-F")]
    other = [k for k in keys if k not in private]
    step = {"one": 1, "eight": 8}.get(method, 64)
    return [
        ("full" if public else "blind", other[j : j + step])
        for j in range(0, len(other), step)
    ] + [("cart", [k]) for k in private]


def probe(q, expected, scene, stats, counts):
    kind, keys = expected
    start, stop = q["start"], q["end"]
    same(q["policy"], kind, "request shape")
    (t,) = q["trace"]
    same(t[:3], ["POST", "lab-quote", 200], "request")
    check(
        all(type(n) is int and n > 0 for n in t[3:])
        and t[3] >= 100
        and t[4] > t[5] + 100
        and stop - start >= sum(t[6:]),
        "response",
    )
    calls, pre, n, us, sessions = next(stats)
    check(
        calls == 3 * int(kind == "cart") and 0 < pre <= n and us > 0 and sessions >= 0,
        "server log",
    )
    counts.update(
        requests=1,
        phpUs=us,
        queries=n,
        wireBytes=t[3] + t[4],
        items=len(keys),
        cartCalls=int(kind == "cart"),
    )
    r = q["result"]
    envelope = {"currency": "KRW", "quantity": 1, "zone": "04524"}
    if kind == "cart":
        (k,) = keys
        if scene == "warm":
            answer = wc.bill("04524", k)
        elif scene == "risk" and k == "OW-C":
            answer = {"status": 400, "error": wc.HELD}
        else:
            answer = {
                "status": 201,
                "unit": unit(k),
                "shipping": 4000,
                "fee": int(scene == "risk" and k == "OW-F"),
                "total": truth(scene, k),
            }
        same(r, {**envelope, "sku": k, **answer}, "independent cart")
        return {k: r.get("total")}
    check(start // MS <= r["at"] <= stop // MS, "snapshot time")
    active = kind == "full" and scene == "risk"
    rows = {
        k: [unit(k), 4000, int(active and k == "OW-F"), 1, int(active and k == "OW-C")]
        for k in keys
    }
    same(list(r["rows"]), keys, "response order")
    same(
        r, {**envelope, "at": r["at"], "rows": rows}, "published price and availability"
    )
    return {k: sum(v[:3]) if v[3] > v[4] else None for k, v in r["rows"].items()}


def bench(records, keys, stats, rep):
    report = {}
    for scene, case in records.items():
        start = catalog(case["sale"], scene, 30)
        prev = case["sale"]["ready"] * MS
        same(
            list(case["costs"]),
            list(plan.ROUNDS[scene])[:: -1 if rep else 1],
            "cost sequence",
        )
        by = {}
        for m, values in case["costs"].items():
            c = Counter()
            results = {}
            for q, expected in zip(values, method_keys(keys, m), strict=True):
                check(prev <= q["start"] < q["end"] < (start + 30000) * MS, "elapsed")
                results.update(probe(q, expected, scene, stats, c))
                prev = q["end"]
            c["elapsedNs"] = prev - values[0]["start"]
            c["firstNs"] = values[0]["end"] - values[0]["start"]
            by[m] = (results, c)
        report[scene] = {}
        for m, (results, c) in by.items():
            c["wrong"] = sum(results[k] != by["cart"][0][k] for k in keys)
            report[scene][m] = dict(c)
    return report


def screens(shop):
    labels = {"blank", *plan.FACES}
    images = {
        k: zlib.decompress(base64.b64decode(v, validate=True))
        for k, v in shop["images"].items()
    }
    check(
        set(images) == labels
        and len(set(images.values())) == 9
        and all(len(v) == 620 * 170 * 4 for v in images.values()),
        "labels",
    )
    same(shop["templates"], {digest(v): k for k, v in images.items()}, "bitmap tags")


def visible(row, start, valid, counts):
    pixels = row["frames"]
    check(len(pixels) == 85 and all(len(g) == 8 for g in pixels), "samples")
    displayed = []
    for i, k in enumerate(plan.FACES):
        prev = run = start
        longest = 0
        prev_on = 0
        seen = False
        for n, group in enumerate(pixels):
            t, key = group[i]
            check(t >= max(prev, start + n * 25 * MS), "screen clock")
            counts["maxGapNs"] = max(counts["maxGapNs"], t - prev)
            prev = t
            if key == "unknown":
                counts["unknown"] += 1
            elif key != "blank":
                check(
                    key == k and key in row["issued"] and t >= row["issued"][key][0],
                    "unissued",
                )
                seen = True
                if t >= start + 2000 * MS:
                    counts["lateFrames"] += 1
                    continue
                if t - prev_on > 100 * MS:
                    run = t
                longest = max(longest, t - run)
                prev_on = t
        check(pixels[0][i][1] == pixels[-1][i][1] == "blank", "boundary")
        if seen and k not in valid:
            counts["falseDisplay"] += 1
        if longest >= 500 * MS and k in valid:
            displayed.append(k)
    counts["visible"] = len(displayed)
    counts["faceTargets"] = len(valid.intersection(plan.FACES))
    return displayed


def trial(row, keys, stats):
    scene, fmt, method = row["scene"], row["format"], row["method"]
    page = row["sale"]
    start = catalog(page, scene, 2) * MS
    cutoff = start + 1000 * MS
    check(
        row["enrolled"] <= row["revoked"] <= page["ready"] < start // MS
        and start <= row["since"] <= row["ready"] < cutoff,
        "watch timing",
    )
    check(row["bytes"] == plan.feed.read(page, fmt, True)[2], "feed size")
    waiting = [k for k in keys if k != "OW-G"]
    same(row["waiting"], waiting, "revoked")
    valid = {k for k in waiting if (truth(scene, k) or 100001) <= 100000}
    stats_row = Counter(targets=len(valid), priceBytes=row["bytes"])
    expected = method_keys(waiting, method)
    calls = row["calls"]
    check(0 < len(calls) <= len(expected), "requests")
    prev = row["ready"]
    processed = []
    sent = []
    successes = []
    for i, q in enumerate(calls):
        check(prev <= q["start"] <= cutoff + MS, "window")
        values = probe(q, expected[i], scene, stats, stats_row)
        prev = q["end"]
        for k, total in values.items():
            if k not in row["decisions"]:
                check(
                    prev >= cutoff - 4 * MS or row["finish"] >= cutoff,
                    "unexplained stop",
                )
                continue
            a, b, good = row["decisions"][k]
            check(prev <= a < cutoff and a <= b, "receipt timing")
            same(good, total == unit(k) + 4000, "verdict")
            prev = b
            processed.append(k)
            if good:
                if b >= cutoff:
                    stats_row["afterCutoff"] += 1
                elif k not in valid:
                    stats_row["wrong"] += 1
                else:
                    successes.append(k)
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
    same(sent, list(row["issued"]), "labels")
    check(
        prev <= row["finish"]
        and (len(processed) == len(waiting) or row["finish"] >= cutoff),
        "early stop",
    )
    stats_row["confirmed"] = len(successes)
    stats_row["issued"] = len(sent)
    seen = visible(row, start, valid, stats_row)
    return {"confirmed": successes, "seen": seen, "counts": dict(stats_row)}


def audit(shop, rep):
    wc.validate_install(shop)
    screens(shop)
    ids = shop["expanded"]
    same(list(ids), list(plan.SKUS), "keys")
    check(
        len(set(ids.values())) == 64
        and all(ids[k] == n for k, n in shop["ids"].items()),
        "ids",
    )
    stats = iter(shop["metrics"])
    probe(shop["warm"], ("cart", ["OW-A"]), "warm", stats, Counter())
    keys = plan.SKUS[:: -1 if rep else 1]
    same(list(shop["bench"]), ["plain", "risk"][:: -1 if rep else 1], "scenes")
    costs = bench(shop["bench"], keys, stats, rep)
    rows = {}
    for row, combo in zip(shop["trials"], plan.matrix(rep), strict=True):
        same([row["scene"], row["format"], row["method"]], list(combo), "order")
        rows["-".join(combo)] = trial(row, keys, stats)
    check(next(stats, None) is None, "extra requests")
    return {"costs": costs, "cases": rows}


def compute():
    reps = [audit(load(mode), bool(i)) for i, mode in enumerate(PINS)]
    costs = {}
    outcomes = {}
    for scene, methods in plan.ROUNDS.items():
        for m in methods:
            costs[scene + "-" + m] = dict(
                sum((Counter(r["costs"][scene][m]) for r in reps), Counter())
            )
            for fmt in ("html", "json"):
                key = f"{scene}-{fmt}-{m}"
                items = [r["cases"][key]["counts"] for r in reps]
                result = sum(map(Counter, items), Counter())
                result["maxGapNs"] = max(r["maxGapNs"] for r in items)
                outcomes[key] = dict(result)
    return {"costs": costs, "outcomes": outcomes, "runs": reps}


def main():
    doc = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(doc, f, indent=2, sort_keys=True)
    same(json.loads(OUT.read_bytes()), doc, "changed report")
    print(
        "On time / displayed / false",
        {
            k: (n["confirmed"], n["visible"], n.get("falseDisplay", 0))
            for k, n in doc["outcomes"].items()
        },
    )


if __name__ == "__main__":
    main()
