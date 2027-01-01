"""Cross-check each client, PHP lane, public price and desktop observation."""

import json
import sys
from collections import Counter, defaultdict, deque
from statistics import median

from . import catch_renew_freshgroup as base
from . import catch_renew_pricecast_workers_capture as capture
from . import catch_renew_pricecast_workers_live as live
from .catch_renew_freshgroup import KEYS, MS, check, digest, same, wave

PINS = {
    "first": "e72c882bb3b41c9265f7b7596c377e030d79761edf611519c1312d1bff051c4a",
    "repeat": "12352d714ac866409116a3050d3e9289f6d9201b90b877f2a4fed167c9bffa14",
}
OUT = capture.path("first").with_name("catch-renew-pricecast-workers.json")


def load(mode):
    raw = capture.path(mode).read_bytes()
    same(digest(raw), PINS[mode], "worker capture")
    doc = json.loads(raw)
    same(doc["sources"], capture.sources(), "harness")
    same(doc["mode"], mode, "installation")
    return doc["shop"]


def lanes(queries, metrics, n):
    by_lane = defaultdict(deque)
    points = []
    for _ in queries:
        m = next(metrics)
        lane, a, b = m[5:]
        check(
            all(type(i) is int for i in (lane, a, b)) and 0 <= lane < n and a < b,
            "PHP process",
        )
        if by_lane[lane]:
            check(by_lane[lane][-1][-1] <= a, "serialized worker")
        by_lane[lane].append(m)
        points.extend([(a, 1), (b, -1)])
    depth = peak = 0
    for _, d in sorted(points):
        depth += d
        peak = max(depth, peak)
    check(1 <= peak <= n, "actual overlap")
    order = []
    for q in queries:
        lane = q.get("lane", 0)
        check(type(lane) is int and by_lane[lane], "worker association")
        m = by_lane[lane].popleft()
        check(
            q["start"] // 1000 - 1 <= m[6] < m[7] <= q["end"] // 1000 + 1, "worker time"
        )
        order.append(m[:5])
    return order, peak


def audit(shop, rep):
    base.old.validate_install(shop)
    wave.screens(shop)
    ids = shop["expanded"]
    same(list(ids), KEYS, "expanded")
    check(
        len(set(ids.values())) == 64
        and all(ids[k] == v for k, v in shop["ids"].items()),
        "ids",
    )
    stats = iter(shop["metrics"])
    bench = [shop["warm"]]
    for r in shop["bench"].values():
        bench.extend([r["full"], *r["carts"]])
    bm, _ = lanes(bench, stats, 1)
    refs, prev = base.benchmark(shop, rep, iter(bm))
    page = shop["warmPage"]
    expiry = base.catalog(page, "plain")
    check(prev <= page["state"]["at"] * MS, "priming")
    prev = page["ready"] * MS
    for lane, q in zip(range(16), shop["primed"], strict=True):
        same(q["lane"], lane, "warm process")
        check(prev <= q["start"] < q["end"] < expiry * MS, "prime timing")
        wave.probe(
            q, ("full", KEYS), "plain", iter(lanes([q], stats, 16)[0]), refs["primed"]
        )
        prev = q["end"]
    results = []
    for (n, method), row in zip(live.matrix(rep), shop["trials"], strict=True):
        same(row["workers"], n, "assignment")
        ordered = []
        peaks = []
        for w in row["waves"]:
            check(all("lane" in q for q in w["events"]), "missing lane")
            found, peak = lanes(w["events"], stats, n)
            ordered.extend(found)
            peaks.append(peak)
        attributed = iter(ordered)
        prev, costs = base.audit_trial(row, ("burst", method), prev, attributed, rep)
        same(list(attributed), [], "meter attribution")
        final = row["waves"][-1]
        elapsed = [(r[7] - final["start"]) / MS for r in final["clients"]]
        results.append((str(n), method, peaks, costs, elapsed))
    same(list(stats), [], "other requests")
    return refs, results


def compute(modes=PINS):
    refs = defaultdict(Counter)
    rows = defaultdict(dict)
    for mode in modes:
        ref, runs = audit(load(mode), mode == "repeat")
        for k, v in ref.items():
            refs[k].update(v)
        for n, method, peaks, costs, elapsed in runs:
            rec = rows[n].setdefault(
                method, {"peaks": [], "times": [], "cost": defaultdict(Counter)}
            )
            rec["peaks"].append(peaks)
            rec["times"].extend(elapsed)
            for k, v in costs.items():
                rec["cost"][k].update(v)
    for methods in rows.values():
        for r in methods.values():
            times = sorted(r.pop("times"))
            r.update(
                medianMs=round(median(times), 3),
                p95Ms=round(times[(len(times) * 95 - 1) // 100], 3),
            )
    return {"inputs": {m: PINS[m] for m in modes}, "reference": refs, "groups": rows}


if __name__ == "__main__":
    result = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(result, f, indent=2, sort_keys=True)
            f.write("\n")
    same(json.loads(OUT.read_bytes()), result, "aggregate")
    for n, ms in result["groups"].items():
        for method, r in ms.items():
            c = r["cost"]["final"]
            print(
                n,
                method,
                r["peaks"],
                r["medianMs"],
                r["p95Ms"],
                *[
                    c[k]
                    for k in [
                        "requests",
                        "within700",
                        "timely",
                        "wrong",
                        "queries",
                        "phpUs",
                        "bothBytes",
                    ]
                ],
            )
