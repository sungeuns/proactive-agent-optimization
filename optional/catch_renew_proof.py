"""Reconstruct origin age, price changes and private screen samples from two labs."""

import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from statistics import median

from . import catch_renew_proof_live as live
from .catch_renew_correct import CATALOG, bounds, pixels

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-proof.json"
PUBLIC = ROOT / "docs/renew-proof-records.js"
PINS = {
    "first": "80886b9dbad3c3c79fc65714d218f6a3f911a8ae51d99e1d584fb222746ee46d",
    "repeat": "ccbf4619c6047a61132e1adc6f4315ca79571146459293ce97b1103ff46399e3",
}


def need(ok):
    if not ok:
        raise ValueError("Publisher evidence mismatch")


def raw(run):
    data = (OUT.parent / "measured" / f"{OUT.stem}-{run}.json").read_bytes()
    need(sha256(data).hexdigest() == PINS[run])
    return json.loads(data)


def truth(row):
    """Verify merchant writes, prices, stock, eligibility and every observation of the log."""
    base = row["base"]
    prev = 0
    state = {}
    for (when, expected), (sent, done, terms), (cost, page) in zip(
        live.schedule(row["case"], base), row["changes"], row["saves"], strict=True
    ):
        need(
            sent >= int(when * 1000)
            and prev < sent <= cost[0] <= done
            and expected == terms
        )
        need(min(cost[1:]) > 0 and sent // 1000 <= page["at"] <= cost[0] // 1000)
        state[terms["id"]] = terms
        items = []
        for pid, p in sorted(state.items()):
            need(p["start"] <= page["at"] < p["end"])
            items.append(
                [
                    pid,
                    CATALOG[pid - 10][1],
                    120000,
                    p["sale"],
                    5000,
                    p["stock"] > 0,
                    p["sale"],
                    p["start"],
                    p["end"],
                ]
            )
        need(
            page
            == {"v": 1, "at": page["at"], "items": items, "more": False, "next": None}
        )
        prev = done
    heads = []
    previous = 0
    times = [cost[0] for cost, page in row["saves"]]
    for tick, (at, done, head) in zip(live.TICKS, row["checks"], strict=True):
        need(base * 1000 + tick <= at <= done and previous < at)
        need(1 <= head <= len(times) and times[head - 1] <= done)
        if head < len(times):
            need(times[head] >= at)
        heads.append(head)
        previous = done
    need(
        sorted(set(heads)) == list(range(1, len(times) + 1)) and heads == sorted(heads)
    )
    return times[-1] if row["case"] in live.RAISE else None


def initial(row, k):
    log = row["logs"][k]
    (a, b, n, catalog), (c, d, m, active) = log["reads"][:2]
    start, page = row["saves"][0]
    seen, event = log["initial"]
    need(event == 'id: 1\ndata: [[10,"CL-01",100000]]\n\n')
    need(
        n > 0
        and m > 0
        and a < b <= log["registered"] <= log["open"] < start[0] <= seen <= c < d
    )
    for begin, done, p in ((a, b, catalog), (c, d, active)):
        live.api.wire.fresh(begin / 1000, p["at"], done / 1000)
        need(p["v"] == 1 and not p["more"] and p["next"] is None)
    need(catalog["items"] == CATALOG and active["items"] == page["items"])
    at, ticket, duration, pid, sku, total = log["shown"]
    end = row["base"] * 1000 + 5000
    need([pid, sku, total] == [10, "CL-01", 100000] and ticket > 0)
    need(
        d <= at < row["base"] * 1000 + 2000
        and end - at - 180 <= duration <= end - d - 180
    )
    return d, end, ticket


def packets(row, k):
    log = row["logs"][k]
    case = row["case"]
    pages = [p for _, p in row["saves"]]
    previous = log["initial"][0]
    stream = []
    indices = [
        (i, j)
        for i in range(len(live.TICKS))
        if (j := live.index(case, k, i)) is not None
    ]
    for (i, j), (arrived, used, raw) in zip(indices, log["events"], strict=True):
        stamp, _, rev = row["checks"][j]
        need(
            previous <= arrived <= log["eof"]
            and stamp <= row["checks"][i][1] <= arrived
        )
        need(raw.encode("ascii") == live.wire(k, pages[:rev], stamp))
        need(used is None or arrived <= used)
        stream.append((stamp, rev, arrived, used))
        previous = arrived
    return stream


def deadline(stream, mode, confirmed, end, change):
    """Recompute the timer from source records without calling the checker."""
    until = end if mode == "end" else confirmed + live.TTL
    prev = 0
    last = confirmed
    stopped = False
    for stamp, rev, _, used in stream:
        if used is None:
            stopped = True
            continue
        need(not stopped and last <= used < until)
        last = used
        if change and rev == 2:
            until = used
        elif mode == "arrival" or mode == "advancing" and stamp > prev:
            until = min(end, used + live.TTL)
        elif mode in ("html", "json", "direct"):
            until = max(used, min(end, stamp + live.TTL))
        prev = stamp
    return until


def observation(row, i, k, change):
    confirmed, end, ticket = initial(row, k)
    log = row["logs"][k]
    need(len(log["reads"]) == 2)
    stream = packets(row, k)
    until = deadline(stream, k, confirmed, end, change)
    return screen(row, i, k, change, until, end, ticket, stream)


def screen(row, i, k, change, until, end, ticket, stream):
    log = row["logs"][k]
    need(until == log["until"])
    if until < end - 180:
        begin, done, closed = log["closed"]
        need(until <= begin <= done and closed == ticket)
    else:
        need("closed" not in log)
    base = row["base"] * 1000
    view = bounds(row, i, k, change or end)
    ok = (
        view["initial_ms"] >= 300
        and not view["reappeared"]
        and view["blank"] + (change or end) <= end
    )
    if change is None:
        ok = ok and view["last"] >= -350
    return {
        "first": view["first"] + (change or end) - base,
        "last": view["last"] + (change or end) - base,
        "blank": view["blank"] + (change or end) - base,
        "bytes": sum(len(v[2]) for v in log["events"]),
        "packets": len(stream),
        "initial_ms": view["initial_ms"],
        "until": until - base,
        "unknown": view["unknown"],
        "reappeared": view["reappeared"],
        "valid": ok,
    }


def audit(run, data, methods=live.LANES, inspect=observation):
    pixels(data)
    need(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    paths = Counter()
    for method, path, size, headers in data["audit"]:
        need(
            method == "GET"
            and size == 0
            and headers == ["accept-encoding", "cache-control", "connection", "host"]
        )
        paths[path] += 1
    lanes = methods if run == "first" else methods[::-1]
    cases = live.CASES if run == "first" else live.CASES[::-1]
    count = len(lanes) * len(cases)
    reads = sum(
        len(log["reads"]) - 1 for row in data["rows"] for log in row["logs"].values()
    )
    need(paths == {live.api.CATALOG: count, live.api.BULLETIN: reads})
    out = []
    for case, row in zip(cases, data["rows"], strict=True):
        need(row["case"] == case and list(row["logs"]) == list(lanes))
        change = truth(row)
        frames = row["frames"]
        base = row["base"] * 1000
        need(all(a <= b and len(s) == len(lanes) for a, b, s in frames))
        need(all(x[1] <= y[0] for x, y in pairwise(frames)))
        need(frames[0][1] < base and frames[-1][0] > base + 5000)
        out.append(
            {
                "run": run,
                "case": case,
                "change": change - base if change else None,
                "end": 5000,
                "max_gap_ms": max(y[1] - x[0] for x, y in pairwise(frames)),
                "lanes": {k: inspect(row, i, k, change) for i, k in enumerate(lanes)},
            }
        )
    return out


def summary(rows, k):
    raises = [r for r in rows if r["change"] is not None]
    stable = [r for r in rows if r["change"] is None]

    def difference(tag):
        return [r["lanes"][k][tag] - r["change"] for r in raises]

    return {
        "raised": len(raises),
        "initial_and_closed": sum(r["lanes"][k]["valid"] for r in raises),
        "median_last_ms": median(difference("last")),
        "median_blank_ms": median(difference("blank")),
        "max_blank_ms": max(difference("blank")),
        "blank_before_change": sum(t < 0 for t in difference("blank")),
        "stable": len(stable),
        "retained": sum(r["lanes"][k]["valid"] for r in stable),
        "sse_bytes": sum(r["lanes"][k]["bytes"] for r in rows),
    }


def sensitivity(samples, ttl=450, every=1, shift=0, restamp=False):
    """Hypothetical timer on recorded arrivals. No claims about new screen samples."""
    raised = []
    retained = invalid = 0
    for row in samples:
        log = row["logs"]["json"]
        end = row["base"] * 1000 + 4820
        timer = live.proof.Display("json", 10, log["reads"][1][1], end, ttl)
        for arrived, _, wire in log["events"][::every]:
            now = max(log["shown"][0], arrived)
            if now >= timer.until:
                break
            rev, stamp, cuts = live.proof.decode("json", wire[6:-2])
            stamp = now if restamp else stamp + shift
            if stamp > now:
                invalid += 1
                timer.until = now
                break
            timer.read(now, live.proof.encode("json", rev, stamp, cuts))
        if row["case"] in live.RAISE:
            raised.append(timer.until - row["saves"][1][0][0])
        else:
            retained += int(timer.until == end)
    return {
        "ttl_ms": ttl,
        "every_nth_message": every,
        "offset_ms": shift,
        "restamped": restamp,
        "premature": sum(lag < 0 for lag in raised),
        "worst_late_ms": max([0, *raised]),
        "retained": retained,
        "future_rejected": invalid,
    }


def report():
    data = {run: raw(run) for run in PINS}
    rows = [row for run in PINS for row in audit(run, data[run])]
    samples = [r for run in data.values() for r in run["rows"]]
    return {
        "sha256": PINS,
        "ttl": live.TTL,
        "period": live.PERIOD,
        "summary": {k: summary(rows, k) for k in live.LANES},
        "simulations": [
            sensitivity(samples, ttl=ttl) for ttl in (240, 300, 450, 600, 900)
        ]
        + [sensitivity(samples, every=n) for n in (2, 3, 4)]
        + [sensitivity(samples, shift=offset) for offset in (-100, 100)]
        + [sensitivity(samples, restamp=True)],
        "rows": rows,
    }


def records(obj):
    value = {k: obj[k] for k in ("ttl", "period")}
    probe = json.loads(OUT.with_name("catch-renew-proof-probe.json").read_bytes())
    value["probes"] = [
        {
            **{k: r[k] for k in ("run", "case", "change")},
            "lanes": {
                name: {key: lane[key] for key in ("blank", "http_count", "attempts")}
                for name, lane in r["lanes"].items()
            },
        }
        for r in probe["rows"]
    ]
    value["rows"] = [
        {
            **{k: r[k] for k in ("run", "case", "change", "end")},
            "lanes": {
                name: {key: lane[key] for key in ("first", "last", "blank", "bytes")}
                for name, lane in r["lanes"].items()
            },
        }
        for r in obj["rows"]
    ]
    return (
        "window.OFFERWATCH_PROOF = " + json.dumps(value, separators=(",", ":")) + ";\n"
    )


def main():
    obj = report()
    need(json.loads(OUT.read_bytes()) == obj and PUBLIC.read_text() == records(obj))
    print(
        "Origin checks",
        len(obj["rows"]),
        "updated alerts",
        len(obj["rows"]) * len(live.LANES),
    )


if __name__ == "__main__":
    main()
