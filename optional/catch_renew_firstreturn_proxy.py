"""Verify decoded HTTP rows, transport cutoffs, offsets and payloads offline."""

import base64
import json
import zlib
from math import ceil
from statistics import median

from . import catch_renew_firstreturn_proxy_gap as gap
from . import catch_renew_firstreturn_proxy_live as live

BASE = live.ROOT / "results"
NAME = "catch-renew-firstreturn-proxy"
OUT = BASE / f"{NAME}.json"
PINS = {
    False: "c41159796ff7915087d6cceb77150fe4d7d2a13ebb15750e2d35ed2336d26bfc",
    True: "4ee7fc498aa58190ca59a57bc90d92bd34964dc940493da1537df94e5603a40f",
}
MODES = live.MODES
need = live.need


def read(idle):
    suffix = "-gap" if idle else ""
    raw = (BASE / "measured" / f"{NAME}{suffix}.json").read_bytes()
    need(live.digest(raw) == PINS[idle])
    return json.loads(raw)


def number(value):
    need(type(value) is int and 0 <= value < 100_000_000)
    return value


def expect_packets(pairs):
    previous = 0
    total = 0
    for t, n in pairs:
        need(number(t) >= previous and number(n) > 0)
        previous = t
        total += n
    return total


def verify_response(r, mode, data, planned, offset, cut, payload):
    need(
        set(r)
        == {
            "publish",
            "writes",
            "offset",
            "complete",
            "body",
            "chunks",
            "seen",
            "coding",
            "framed",
            "headers",
            "finished",
        }
    )
    need(number(r["offset"]) == offset)
    limit = 63 if cut else 101
    need(len(r["publish"]) == limit - offset)
    need(r["publish"] == sorted(r["publish"]))
    for step, at in enumerate(r["publish"], offset):
        need(number(at) >= planned[step])
    need(r["complete"] is (not cut))
    source_gzip = MODES[mode][1] is not None
    proxy_gzip = mode in ("proxyGzip", "proxyGzipOffBuffer")
    zipped = source_gzip or proxy_gzip
    need(r["coding"] == ("gzip" if zipped else "identity"))
    original = expect_packets(r["writes"])
    need(r["writes"] and r["writes"][0][0] >= r["publish"][0])
    if not source_gzip:
        need(len(r["writes"]) == limit - offset)
        need(all(n == len(data[i]) for i, (_, n) in enumerate(r["writes"], offset)))
        need(all(w[0] >= p for w, p in zip(r["writes"], r["publish"], strict=True)))
        need(original == sum(len(v) for v in data[offset:limit]))
    if not proxy_gzip:
        need(original == len(payload))
    need(len(payload) == expect_packets(r["chunks"]))
    need(number(r["headers"]) > 0 and number(r["finished"]) >= r["publish"][-1])
    frame = sum(n + len(f"{n:x}") + 4 for t, n in r["chunks"]) + (0 if cut else 5)
    need(frame == number(r["framed"]))
    codec = zlib.decompressobj(31) if zipped else None
    pending = b""
    cursor = 0
    observed = 0
    # An unbuffered proxy can send the gzip header before the first price.
    # Receipt still requires a complete decoded row after its own publication.
    previous = 0 if proxy_gzip else r["writes"][0][0]
    for t, n in r["chunks"]:
        need(t >= previous)
        previous = t
        item = payload[cursor : cursor + n]
        cursor += n
        if codec:
            item = codec.decompress(item)
            need(not codec.unused_data and not codec.unconsumed_tail)
        parts = (pending + item).split(b"\n")
        pending = parts.pop()
        for part in parts:
            idx = offset + observed
            need(
                idx < limit and part + b"\n" == data[idx] and observed < len(r["seen"])
            )
            seq, when = r["seen"][observed]
            need(
                number(seq) == idx + 1
                and number(when) >= max(previous, r["publish"][observed])
            )
            previous = when
            observed += 1
    need(len(r["seen"]) == observed and r["finished"] >= previous)
    if codec is not None:
        need(codec.eof is (not cut))
    need(not pending)
    if not cut:
        need(offset + observed == 101)
    return observed


def p95(xs):
    return sorted(xs)[ceil(len(xs) * 0.95) - 1]


def arrivals(r):
    return [when - t for (seq, when), t in zip(r["seen"], r["publish"], strict=True)]


def hist(xs):
    return {str(ms): sum(v < 1000 * ms for v in xs) for ms in (50, 200, 350)}


def stats(runs, mode):
    rows = [(r["rank"], r["origin"]["records"][mode]) for r in runs]
    all_us = [t for rank, r in rows for t in arrivals(r)]
    wanted = [arrivals(r)[rank - 1] for rank, r in rows]
    return {
        "lines": len(all_us),
        "p95_us": p95(all_us),
        "p95_by_pass_us": [
            p95(
                [
                    t
                    for row in runs
                    if row["run"] == i
                    for t in arrivals(row["origin"]["records"][mode])
                ]
            )
            for i in (0, 1)
        ],
        "max_us": max(all_us),
        "watch_p95_us": p95(wanted),
        "watch": hist(wanted),
        "median_body_bytes": median(
            sum(n for _, n in row["chunks"]) for _, row in rows
        ),
        "median_framed_bytes": median(row["framed"] for _, row in rows),
        "median_chunks": median(len(row["chunks"]) for _, row in rows),
    }


def recovery(cuts, mode):
    received = []
    replay = []
    for row in cuts:
        a, b = (row[k]["records"][mode] for k in ("origin", "retry"))
        received.append(len(a["seen"]))
        replay.append(b["framed"])
        need([v[0] for v in a["seen"] + b["seen"]] == list(range(1, 102)))
    return {
        "before_cut_min": min(received),
        "before_cut_max": max(received),
        "replayed_rows": len(cuts) * 101 - sum(received),
        "replayed_framed_bytes": sum(replay),
        "lost_if_assumed_63": len(cuts) * 63 - sum(received),
    }


def verify(doc, idle):
    need(set(doc) == {"sources", "python", "zlib", "trials", "payloads"})
    need(doc["sources"] == live.sources() | (gap.additions() if idle else {}))
    need(doc["python"] == "3.14.6" and doc["zlib"] == "1.3.2")
    bodies = {}
    for key, encoded in doc["payloads"].items():
        body = base64.b64decode(encoded, validate=True)
        need(live.digest(body) == key)
        bodies[key] = body
    used = set()
    cases = list(gap.design() if idle else live.design())
    need(len(doc["trials"]) == len(cases))
    for row, (case, times) in zip(doc["trials"], cases, strict=True):
        need(set(row) == set(case) | {"origin"} | ({"retry"} if case["cut"] else set()))
        need(all(type(row[k]) is type(v) and row[k] == v for k, v in case.items()))
        lines = live.lines(row["rank"])
        cursors = dict.fromkeys(MODES, 0)
        for step in ["origin", "retry"] if case["cut"] else ["origin"]:
            group = row[step]
            need(
                set(group) == {"records", "start"}
                and set(group["records"]) == set(MODES)
            )
            planned = [
                number(group["start"]) + (t if step == "origin" else 0) for t in times
            ]
            for k, r in group["records"].items():
                key = r["body"]
                need(key in bodies)
                used.add(key)
                cursors[k] += verify_response(
                    r,
                    k,
                    lines,
                    planned,
                    cursors[k],
                    case["cut"] and step == "origin",
                    bodies[key],
                )
        need(set(cursors.values()) == {101})
    need(set(bodies) == used)
    stable = [r for r in doc["trials"] if not r["cut"]]
    cuts = [r for r in doc["trials"] if r["cut"]]
    result = {
        "observations": len(stable),
        "attempts": len(MODES) * (len(stable) + 2 * len(cuts)),
        "modes": {k: stats(stable, k) for k in MODES},
    }
    if cuts:
        result["forced_cuts"] = len(cuts) * len(MODES)
        result["recovery"] = {k: recovery(cuts, k) for k in MODES}
    return result


def replay():
    first, second = (read(i) for i in (False, True))
    a, b = verify(first, False), verify(second, True)
    before = [
        r
        for r in first["trials"]
        if not r["cut"] and r["rank"] in (1, 20, 21) and r["lag"] == 120
    ]
    pairs = {}
    for mode in MODES:
        counts = [0, 0, 0, 0]
        for x, y in zip(before, second["trials"], strict=True):
            need(all(x[k] == y[k] for k in ("run", "shop", "rank", "lag")))
            left, right = [
                arrivals(r["origin"]["records"][mode])[r["rank"] - 1] < 350000
                for r in (x, y)
            ]
            counts[int(not left) * 2 + int(not right)] += 1
        pairs[mode] = dict(
            zip(("both", "lost", "gained", "neither"), counts, strict=True)
        )
    return {
        "evidence": [PINS[False], PINS[True]],
        "clock": "microseconds from origin processing to incremental JSON parse",
        "continuous": a,
        "idle_500ms": b,
        "watch_pairs_350ms": pairs,
    }


def frozen():
    actual = replay()
    need(json.loads(OUT.read_bytes()) == actual)
    return actual


if __name__ == "__main__":
    print(json.dumps(frozen(), indent=2))
