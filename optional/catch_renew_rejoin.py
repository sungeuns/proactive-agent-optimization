"""Audit the complete stop/start boundary and score the second process by its pixels."""

import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import median

from tools import offerwatch_renew_bulletin as api

from . import catch_renew_rejoin_live as live
from .catch_renew_sift import CATALOG
from .catch_renew_watchlist import continuous, pixels

OUT = Path(__file__).resolve().parents[1] / "results/catch-renew-rejoin.json"
PINS = {
    "first": "dff2002ccc47f252233776aaf8125752fef95d5cab10ac4f867932a1d578044a",
    "repeat": "fe5cbeffa19098301dd10bd012d6258c057a412499a3e481613972bdb982ce2f",
    "controls": "6749ede21c07fb2eb5b7c5a76ebf8472cd52321a0d5d8a6855910df14bc6eb8a",
    "compare": "d5e4d63b6530b6af968027aaae9c2f1e935f67d01b7d3332186c40609bbde8ce",
}


def need(ok):
    if not ok:
        raise ValueError("rejoin observations disagree")


def raw(group):
    blob = (OUT.parent / "measured" / f"catch-renew-rejoin-{group}.json").read_bytes()
    need(sha256(blob).hexdigest() == PINS[group])
    return json.loads(blob)


def seller(row, schedule=live.schedule):
    """Derive sale and stock rows from the controls, not from subscriber decisions."""
    case, phase, base = (row[k] for k in ("case", "phase", "base"))
    initial, *later = row["saves"]
    need(initial[0][0] < row["stopped"] < base * 1000)
    need(initial[1]["items"] == [])
    state = {}
    plan = schedule(case, phase, base)
    previous = row["stopped"]
    for (due, planned), (a, b, change), (cost, page) in zip(
        plan, row["changes"], later, strict=True
    ):
        need(change == planned and previous <= a < b and a >= int(due * 1000))
        need(
            a <= cost[0] <= b
            and min(cost[1:]) > 0
            and a // 1000 <= page["at"] <= cost[0] // 1000
        )
        previous = b
        state[change["id"]] = change
        items = []
        for pid, s in sorted(state.items()):
            if s["sale"] and s["start"] <= page["at"] < s["end"]:
                items.append(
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
        need(items == page["items"] and not page["more"] and page["next"] is None)
    return [s for _, s in row["saves"]]


def startup(row, kind):
    old = row["initial"][kind]
    log = row["logs"][kind]
    need(old["pid"] != log["pid"] and len(old["reads"]) == 1)
    a, b, n, at, items = old["reads"][0]
    need(items == CATALOG and n > 0)
    api.wire.fresh(a / 1000, at, b / 1000)
    need(
        old["boot"]
        <= a
        < b
        <= old["enter"]
        <= old["closed"]
        <= old["exit"]
        <= row["stopped"]
    )
    need(old["cursor"] == 0 and old["saved"] == old["pending"] == log["cursor"] == 1)
    need(len(old["events"]) == 1 and "notice" not in old and "trigger" not in old)
    stamp, message, hit = old["events"][0]
    need(
        old["enter"] <= stamp <= old["closed"]
        and message == "id: 1\ndata: []\n\n"
        and not hit
    )
    need(
        any(
            k == "init" and old["enter"] <= ts <= stamp
            for ts, k, *_ in row["connections"]
        )
    )
    need(row["base"] * 1000 <= log["boot"] <= log["reads"][0][0])


def connection(row, kind, pages):
    log = row["logs"][kind]
    base = row["base"] * 1000
    if kind in ("direct", "paced"):
        need(log["saved"] == 1 and "events" not in log and "trigger" not in log)
        need(len(log["reads"]) == 2 and log["reads"][0][1] <= log["reads"][1][0])
        due = base + (4000 if kind == "direct" else 3000)
        if kind == "paced":
            need(base + 1000 <= log["reads"][0][0] < base + 1250)
        need(due <= log["reads"][1][0] < due + 250)
        return 0, 0
    need(len(log["reads"]) == 1)
    ((started, _, cursor, head),) = [c for c in row["connections"] if c[1] == kind]
    need(cursor == 1 and 1 <= head <= len(pages))
    need(log["boot"] <= log["enter"] <= started <= log["closed"] <= log["exit"])
    need(log["closed"] >= base + 6000)
    need(row["saves"][head - 1][0][0] <= started)
    if head < len(pages):
        need(started <= row["saves"][head][0][0])
    if kind == "history":
        seqs = list(range(2, head + 1))
    elif kind == "tail" or head == cursor:
        seqs = []
    else:
        seqs = [head]
    seqs.extend(range(head + 1, len(pages) + 1))
    need(log["saved"] == (seqs[-1] if seqs else cursor))
    trigger = 0
    size = 0
    previous = started
    triggered_at = log["closed"]
    for seq, (stamp, data, hit) in zip(seqs, log["events"], strict=True):
        need(
            previous <= stamp <= log["closed"] and stamp >= row["saves"][seq - 1][0][0]
        )
        previous = stamp
        page = pages[seq - 1]
        need(
            data.encode("ascii")
            == live.frame(kind, seq, page, started if seq <= head else 0)
        )
        size += len(data)
        consent = row["case"] != "withdraw" and not (
            trigger and "notice" in log and stamp >= log["notice"][0]
        )
        match = any(
            p[0:2] == [10, "CL-01"]
            and p[5]
            and p[3] + p[4] <= 100000
            and (kind != "dated" or stamp < p[8] * 1000)
            and (kind != "seller" or seq > head or started < p[8] * 1000)
            and (kind != "slow" or stamp - 2000 < p[8] * 1000)
            for p in page["items"]
        )
        need((consent and match) is hit)
        if hit and trigger == 0:
            trigger = seq
            triggered_at = stamp
    need(log["trigger"] == trigger and triggered_at <= log["reads"][0][0])
    return size, log["closed"] - log["enter"]


def lane(row, kind, index, pages, positive, check_stream=connection):
    startup(row, kind)
    events, opened = check_stream(row, kind, pages)
    log = row["logs"][kind]
    base = row["base"] * 1000
    start = base + row["phase"] * 1000
    target = start
    end = start + 4000
    found = None
    for sent, got, n, at, rows, decision in log["reads"]:
        need(base <= sent < got <= decision <= log["exit"] and n > 0)
        api.wire.fresh(sent / 1000, at, got / 1000)
        page = api.parse(
            json.dumps(
                {"v": 1, "at": at, "items": rows, "next": None, "more": False}
            ).encode(),
            api.BULLETIN,
        )
        for item in rows:
            need(any(item in snap["items"] for snap in pages))
        product = page.items.get(10)
        if (
            product
            and product.stock
            and product.total <= 100000
            and got < product.end * 1000 - 550
            and row["case"] != "withdraw"
        ):
            need(product.total == 100000 and product.end == product.start + 4)
            # The first eligible check consumes consent, even if a later
            # periodic check would have found another sale at the same price.
            if found is None:
                found = decision
                start, end = product.start * 1000, product.end * 1000
                need(start == target or (kind == "direct" and start < target))
            else:
                need(log["notice"][0] <= sent)
    best, late = continuous(row["frames"], index, "exact", start, end)
    need(late == 0)
    need(("notice" in log) == (found is not None))
    need(log["pending"] == int(found is None and row["case"] != "withdraw"))
    if found is None:
        need(not best)
    else:
        notice = log["notice"]
        need(
            positive
            and found <= notice[0] < end
            and notice[1:] == [10, "CL-01", 100000, end // 1000, True]
        )
        need(not best or best[0] >= found)
    result = {
        "shown": bool(start == target and best and best[1] - best[0] >= 300),
        "visible_after_resume_ms": [t - base for t in best],
        "boot_ms": log["boot"] - base,
        "trigger": log.get("trigger"),
        "response_ms": [v[1] - base for v in log["reads"]],
        "stream_ms": opened,
        "signal_bytes": events,
        "body_bytes": events + sum(v[2] for v in log["reads"]),
        "unknown": sum(f[index] == "unknown" for f in row["frames"]),
    }
    if start < target:
        # Report even the old alert's pixels. A price correction can
        # invalidate the old amount before its scheduled expiry.
        change, published = row["changes"][1][0], row["saves"][2][0][0]
        for name, cutoff in (("before_edit", change), ("before_publish", published)):
            earlier, _ = continuous(
                row["frames"], index, "exact", start, min(end, cutoff)
            )
            result[name] = bool(earlier and earlier[1] - earlier[0] >= 300)
        result["stale_pixels"] = sum(
            f[0] >= published and f[index] == "exact" for f in row["frames"]
        )
    return result


def audit(group, data, study=live, check_stream=connection):
    pixels(data)
    need(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    n = len(data["rows"])
    paths = Counter()
    for method, path, size, headers in data["audit"]:
        need(
            method == "GET"
            and size == 0
            and headers == ["accept-encoding", "cache-control", "connection", "host"]
        )
        paths[path] += 1
    kinds = study.lanes(group)
    streams = [k for k in kinds if k not in ("direct", "paced")]
    count = len(kinds)
    need(
        paths == {api.CATALOG: count * n, api.BULLETIN: (2 * count - len(streams)) * n}
    )
    need([(r["case"], r["phase"]) for r in data["rows"]] == study.GROUPS[group])
    result = []
    for row in data["rows"]:
        need(list(row["initial"]) == list(row["logs"]) == list(kinds))
        need(
            len(
                {
                    log["pid"]
                    for logs in (row["initial"], row["logs"])
                    for log in logs.values()
                }
            )
            == 2 * count
        )
        need(
            Counter(c[1] for c in row["connections"])
            == Counter(["init"] * count + streams)
        )
        need(all(c[2:] == [None, 1] for c in row["connections"] if c[1] == "init"))
        frames = row["frames"]
        need(
            all(len(f) == count + 1 for f in frames)
            and all(a[0] < b[0] for a, b in pairwise(frames))
        )
        need(
            frames[0][0] < row["base"] * 1000
            and frames[-1][0] > (row["base"] + 6) * 1000
        )
        snapshots = seller(row, study.schedule)
        outcomes = {
            k: lane(row, k, i, snapshots, group != "controls", check_stream)
            for i, k in enumerate(kinds, 1)
        }
        result.append({"case": row["case"], "phase": row["phase"], "results": outcomes})
    return result


def summary(rows):
    out = {}
    for kind in rows[0]["results"]:
        values = [r["results"][kind] for r in rows]
        times = [v["visible_after_resume_ms"][0] for v in values if v["shown"]]
        out[kind] = {
            "shown": len(times),
            "trials": len(rows),
            "resume_gets": len(rows) * 2,
            "median_visible_ms": median(times) if times else None,
            "median_boot_ms": median(v["boot_ms"] for v in values),
            "median_stream_ms": median(v["stream_ms"] for v in values),
            "signal_bytes": sum(v["signal_bytes"] for v in values),
            "body_bytes": sum(v["body_bytes"] for v in values),
            "unknown": sum(v["unknown"] for v in values),
        }
    return out


def digest():
    runs = {g: audit(g, raw(g)) for g in live.GROUPS}
    return {
        "pooled": summary(runs["first"] + runs["repeat"]),
        "controls": summary(runs["controls"]),
        "compare": summary(runs["compare"]),
        "runs": runs,
    }


def main():
    result = digest()
    need(result == json.loads(OUT.read_bytes()))
    print("Rejoin verified", {k: v["shown"] for k, v in result["pooled"].items()})


if __name__ == "__main__":
    main()
