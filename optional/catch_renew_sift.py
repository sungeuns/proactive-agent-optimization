"""Check seller saves, public event bytes, rechecks and actual notification pixels."""

import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import median

from tools import offerwatch_renew_bulletin as api
from tools import offerwatch_renew_sift as hints

from .catch_renew_sift_live import GROUPS, LANES, schedule
from .catch_renew_watchlist import continuous, pixels

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-sift.json"
PINS = {
    "batch": "15c12376bb78208056c5a7ccba175193e731bfe0cd08839404de72f130d59faf",
    "first": "b304da3a665f4968eaa6e1e95d5b7f093694109572da768ca84b0b36cd6319af",
    "again": "31b2083efe222c8f994e4054c62f28dea911a3a1b4f94adfcdb7cef27c157238",
    "silent": "76eab4e20ad7c936dc51faca8f1ea18636d42adbad77c1224a83b46cb719bb7e",
}
CATALOG = [
    [pid, f"CL-0{pid - 9}", 120000, 120000, 5000, True, None, None, None]
    for pid in (10, 11)
]


def need(ok):
    if not ok:
        raise ValueError("sift evidence mismatch")


def raw(name):
    data = (OUT.parent / "measured" / f"catch-renew-sift-{name}.json").read_bytes()
    need(sha256(data).hexdigest() == PINS[name])
    return json.loads(data)


def snapshots(row):
    state = {}
    expected = list(schedule(row["case"], row["base"], row["phase"]))
    checks = []
    prev = 0
    for (due, terms), (a, b, actual), (cost, page) in zip(
        expected, row["changes"], row["saves"], strict=True
    ):
        need(terms == actual and prev <= a < b and a >= int(due * 1000))
        need(a <= cost[0] <= b and cost[1] > 0 and cost[2] > 0)
        need(a // 1000 <= page["at"] <= cost[0] // 1000)
        prev = b
        state.setdefault(terms["id"], {}).update(terms)
        active = []
        for pid, s in sorted(state.items()):
            if s["sale"] and s["start"] <= page["at"] < s["end"]:
                active.append(
                    [
                        pid,
                        CATALOG[pid - 10][1],
                        120000,
                        s["sale"],
                        5000,
                        s["stock"] > 0,
                        s["sale"],
                        s["start"],
                        s["end"],
                    ]
                )
        need(page["items"] == active)
        parsed = api.parse(json.dumps(page).encode(), api.BULLETIN)
        checks.append((cost[0], hints.rows(parsed)))
    return checks


def stream(log, kind, changes, base, withdrawn):
    a, b = log["open"]
    need(log["enrolled"] <= a < b < base and log["close"] >= base + 7000)
    if withdrawn:
        need(log["removed"] <= a)
    first = 0
    size = 0
    prev = b
    for seq, ((at, offers), (received, text, hit)) in enumerate(
        zip(changes, log["events"], strict=True), 1
    ):
        need(prev <= received <= log["close"] and at <= received)
        prev = received
        data = text.encode("ascii")
        need(data == hints.event(kind, seq, offers))
        size += len(data)
        active = not withdrawn and not (
            "submit" in log and log["submit"][0] <= received and first
        )
        watch = {10: ("CL-01", 100000)} if active else {}
        need(hints.match(kind, data, seq, watch) is hit)
        if hit and not first:
            first = seq
    need(first == log["trigger"])
    when = log["events"][first - 1][0] if first else log["close"]
    need(when <= log["reads"][1][0])
    return size, log["close"] - a


def lane(row, kind, idx, start, saves, valid):
    base = row["base"] * 1000
    withdrawn = row["case"] == "withdraw"
    log = row["logs"][kind]
    reads = log["reads"]
    sent, received, n, at, registered = reads[0]
    need(registered == CATALOG and sent < received <= log["enrolled"] < base and n > 0)
    need(sent // 1000 <= at <= received // 1000)
    need(withdrawn == ("removed" in log))
    if withdrawn:
        need(log["enrolled"] <= log["removed"] < base)
    if kind == "fixed":
        need(len(reads) == 3 and "events" not in log)
        need(
            all(
                base + ms <= q[0] < base + ms + 250
                for ms, q in zip([2000, 6000], reads[1:], strict=True)
            )
        )
        size = duration = 0
    else:
        need(len(reads) == 2)
        size, duration = stream(log, kind, saves, base, withdrawn)
    found = None
    end = start + 3000
    for sent, received, count, at, items, decision in reads[1:]:
        need(base <= sent < received <= decision and 0 < count < 1048576)
        api.wire.fresh(sent / 1000, at, received / 1000)
        response = {"v": 1, "at": at, "items": items, "next": None, "more": False}
        products = api.parse(json.dumps(response).encode(), api.BULLETIN).items
        for p in products.values():
            need(
                p.id in (10, 11)
                and p.sku == CATALOG[p.id - 10][1]
                and p.regular == 120000
                and p.fee == 5000
            )
            need(any(list(p) in page["items"] for _, page in row["saves"]))
        item = products.get(10)
        if (
            item
            and item.stock
            and item.total <= 100000
            and not withdrawn
            and received < item.end * 1000 - 550
        ):
            need(
                item.total == 100000
                and item.start * 1000 == start
                and item.end * 1000 == end
            )
            need(found is None)
            found = decision
    need(("submit" in log) == (found is not None))
    best, late = continuous(row["frames"], idx, "exact", start, end)
    need(not late)
    if found is not None:
        submitted = log["submit"]
        need(
            submitted[1:] == [10, "CL-01", 100000, end // 1000, True]
            and found <= submitted[0] < end
        )
        need(not best or best[0] >= found)
    else:
        need(not best)
    if not valid:
        need(not best and not found)
    return {
        "shown": bool(best and best[1] - best[0] >= 300),
        "screen_ms": [t - start for t in best],
        "trigger": log.get("trigger"),
        "event_bytes": size,
        "open_ms": duration,
        "watch_bytes": size + sum(v[2] for v in reads[1:]),
        "recheck_ms": [v[1] - start for v in reads[1:]],
        "unknown": sum(f[idx] == "unknown" for f in row["frames"]),
    }


def audit(name, data):
    pixels(data)
    versions = data["versions"]
    need(versions["wordpress"] == "7.2" and versions["woocommerce"] == "11.4.1")
    paths = Counter()
    for method, path, size, headers in data["audit"]:
        need(
            method == "GET"
            and size == 0
            and headers == ["accept-encoding", "cache-control", "connection", "host"]
        )
        paths[path] += 1
    n = len(data["rows"])
    need(paths == {api.CATALOG: n * 5, api.BULLETIN: n * 6})
    need([(row["case"], row["phase"]) for row in data["rows"]] == GROUPS[name])
    rows = []
    for row in data["rows"]:
        start = (row["base"] + row["phase"]) * 1000
        need(list(row["logs"]) == list(LANES))
        frames = row["frames"]
        need(frames[0][0] < row["base"] * 1000 and frames[-1][0] > start + 3000)
        need(
            all(len(v) == 6 for v in frames)
            and all(a[0] < b[0] for a, b in pairwise(frames))
        )
        saves = snapshots(row)
        observations = {
            key: lane(row, key, i, start, saves, name != "silent")
            for i, key in enumerate(LANES, 1)
        }
        rows.append({"case": row["case"], "phase": row["phase"], "lanes": observations})
    return rows


def summarize(rows):
    out = {}
    for kind in LANES:
        logs = [r["lanes"][kind] for r in rows]
        times = [v["screen_ms"][0] for v in logs if v["shown"]]
        out[kind] = {
            "shown": len(times),
            "trials": len(logs),
            "gets": len(logs) * 3,
            "first_ms": median(times) if times else None,
            "event_bytes": sum(v["event_bytes"] for v in logs),
            "watch_bytes": sum(v["watch_bytes"] for v in logs),
            "open_ms": median(v["open_ms"] for v in logs),
            "unknown": sum(v["unknown"] for v in logs),
        }
    return out


def cohort(data):
    """Recompute per-watch decisions. Network completion alone is not a success."""
    from .catch_renew_sift_batch_live import ORDER, N

    need(len(data["rows"]) == len(ORDER))
    need(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    need([r["mode"] for r in data["rows"]] == list(ORDER))
    paths = Counter()
    for method, path, size, headers in data["audit"]:
        need(
            method == "GET"
            and size == 0
            and headers == ["accept-encoding", "cache-control", "connection", "host"]
        )
        paths[path] += 1
    results = []
    for row in data["rows"]:
        mode = row["mode"]
        start = row["start"]
        t = start * 1000
        sent, got, amount, at, products = row["catalog"]
        api.wire.fresh(sent / 1000, at, got / 1000)
        need(
            products == CATALOG
            and amount > 0
            and got <= row["enrolled"] < t < row["saved"] <= row["ready"]
        )
        need(row["event"].encode() == hints.event("json", 1, [[10, "CL-01", 100000]]))
        need(len(row["batches"]) == (N if mode == "separate" else 1))
        members = []
        eligible = []
        watch_bytes = 0
        finished = []
        for (sent, got, size, at, items), decisions in row["batches"]:
            need(row["ready"] <= sent < got and size > 0)
            api.wire.fresh(sent / 1000, at, got / 1000)
            need(len(decisions) == 1 if mode == "separate" else bool(decisions))
            watch_bytes += size
            actual = [[10, "CL-01", 120000, 95000, 5000, True, 95000, start, start + 3]]
            need(items == ([] if mode == "cancel" or at >= start + 3 else actual))
            for i, now, done, found in decisions:
                members.append(i)
                need(got <= now <= done and now - sent <= 3000)
                valid = mode != "mixed" or i % 4 == 0
                can = bool(items and valid and now < t + 2450)
                need(found == ([[10, "CL-01", 100000, start + 3]] if can else []))
                finished.append(done - t)
                if can and done < t + 2450:
                    eligible.append(i)
        need(members == [i for i in range(N) if mode != "mixed" or i % 4 < 2])
        results.append(
            {
                "mode": mode,
                "enrollments": N,
                "decisions": len(members),
                "on_time": len(eligible),
                "rechecks": len(row["batches"]),
                "body_bytes": watch_bytes,
                "with_enrollment_bytes": watch_bytes + amount,
                "ready_ms": row["ready"] - t,
                "last_ms": max(finished),
            }
        )
    need(
        paths
        == {api.CATALOG: len(ORDER), api.BULLETIN: sum(r["rechecks"] for r in results)}
    )
    return results


def digest():
    groups = {name: raw(name) for name in GROUPS}
    results = {name: audit(name, data) for name, data in groups.items()}
    costs = [cost for d in groups.values() for r in d["rows"] for cost, _ in r["saves"]]
    return {
        "pooled": summarize(results["first"] + results["again"]),
        "controls": summarize(results["silent"]),
        "seller": {
            "reads": len(costs),
            "sql": sum(c[2] for c in costs),
            "median_ms": median(c[1] for c in costs) / 1e6,
        },
        "runs": results,
        "batch": cohort(raw("batch")),
    }


def main():
    data = digest()
    need(json.loads(OUT.read_bytes()) == data)
    print("Sift verified", {k: v["shown"] for k, v in data["pooled"].items()})


if __name__ == "__main__":
    main()
