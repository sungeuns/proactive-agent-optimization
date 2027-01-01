"""Verify both disposable shops against the same 200 fresh independent cart observations."""

import json
from collections import Counter

from . import lantern_flash_run as run
from . import lantern_route_trial as prior
from .lantern_flash_run import (
    LOSS,
    ROOT,
    SAMPLES,
    SCHEDULE,
    base,
    canonical,
    flash,
    need,
    route,
    seller,
)
from .lantern_route_trial import exact, frames, reference, state, timed

FILES = [
    ROOT / "results/measured" / ("lantern-flash" + suffix + ".json")
    for suffix in ("", "-repeat")
]
PINS = (
    "a744ba41277c868ff74ca7250657c990de3cc61b89118576df03e661df6e2293",
    "7e07ceb2518e5a478b3c2e0d521b5bd7181baac979f21cfb733f1eaaeddd9a61",
)


def load(retry):
    raw = FILES[retry].read_bytes()
    need(base.digest(raw) == PINS[retry])
    data = json.loads(raw)
    exact(canonical(data) == raw, True)
    return data


def screen(trace, code, amount, edit, start, limit):
    key = f"{code}-{amount}exact"
    sent, points = trace
    need(all(label in ("blank", "unknown", key) for t, label, u in points))
    rows = [[t, "exact" if v == key else v, u] for t, v, u in points]
    outcome = frames([sent, rows], start, limit)
    need(outcome["gap"] <= 100 and outcome["ok"] == 1 and outcome["cleared"] < limit)
    return [
        code,
        amount,
        outcome["first"] - edit,
        outcome["visible"],
        limit - outcome["cleared"],
    ]


def verify(record, retry, *, grouped=False):
    original = prior.load()
    exact(record["sources"], run.sources())
    exact(record["retry"], retry)
    exact(record["runtime"], run.runner.versions())
    for label in ("activation", "store", "before", "after"):
        exact(record[label], original[label])
    exact(sorted(record["templates"]), sorted(run.FOCUS))
    for key in run.FOCUS:
        exact(sorted(record["templates"][key].values()), sorted([*run.PANELS, "blank"]))
    roster = run.roster()
    counts = Counter()
    trace = []
    old = None
    last = 0
    previous = {}
    for seq, (row, config, source) in enumerate(
        zip(record["rows"], SCHEDULE, original["rows"], strict=True), 1
    ):
        start = row["edit"][0]
        ceiling = start + 5000
        saved = timed(row["edit"], last, ceiling)
        exact(saved["ids"], [1, 2, 3, 4])
        need(start <= saved["done"] <= row["edit"][2] + 1)
        packet, meta = timed(row["full"], row["edit"][2], ceiling)
        exact(packet["seq"], seq)
        exact(packet["state"], state(config))
        need(
            row["full"][0]
            <= packet["at"]
            <= row["full"][2]
            < packet["expires"]
            <= 1000 * meta["until"]
        )
        route.verify(old["state"] if old else None, packet, row["full"][2])
        need(len(meta["checks"]) == len(packet["receipts"]))
        exact(len(meta["queries"]), 1 + int(bool(packet["receipts"])))
        counts.update(
            public_reads=len(meta["queries"]),
            public_carts=len(meta["checks"]),
            full_bytes=len(flash.encode(packet)) + 1,
        )
        for index, info in enumerate(meta["checks"]):
            add = int(not grouped or index == 0)
            exact(info["adds"], add)
            need(info["queries"] > 0 and len(info["sizes"]) == 1 + 2 * add)
        limit = min(ceiling, packet["expires"])
        msg = timed(row["notice"], row["full"][2], limit)
        exact(msg, seller.compact(old, packet, row["notice"][2]))
        old = packet
        delivered = bool(msg and (retry or seq not in LOSS))
        send = row["notice"][2]
        if msg:
            counts.update(
                drops=1,
                copies=1 + int(retry),
                drop_bytes=(len(flash.encode(msg)) + 1) * (1 + int(retry)),
            )
            if retry:
                exact(timed(row["repeat"], send + 399, limit), msg)
                if seq in LOSS:
                    send = row["repeat"][2]
            else:
                need("repeat" not in row)
        border = max(q[2] for q in row["truth"]) + 1
        last = border - 1
        truth = {}
        samples = {}
        for code, c, ref in zip(SAMPLES, row["truth"], source["truth"], strict=True):
            truth[code] = reference(c, config, code, send, border)
            exact(c[1]["cart"], ref[1]["cart"])
            samples[c[1]["zone"]] = c[1]["cart"]
        for proof in packet["receipts"]:
            exact(proof["cart"], samples[proof["zone"]])
        expected = []
        focus = {}
        for w in roster:
            code = w["code"]
            eligible = seq > 1 and truth[code] <= w["cap"] < previous[code]
            if msg:
                match = [p for p in msg["drops"] if p[0] <= code <= p[1]]
                exact(
                    match, [p for p in match if p[2:] == [previous[code], truth[code]]]
                )
                exact(len(match), int(previous[code] > truth[code]))
            if eligible:
                counts["opportunities"] += 1
                if delivered:
                    expected.append(
                        {
                            "slot": w["slot"],
                            "sku": "LOC01",
                            "sample_krw": truth[code],
                            "use_before_ms": limit,
                        }
                    )
                    if code in run.FOCUS and w["cap"] == 100000:
                        focus[code] = truth[code]
        previous = truth
        exact(sorted(row["screens"]), sorted(focus))
        entry = {"seq": seq, "hits": len(expected), "panels": []}
        if seq == 1:
            exact(timed(row["init"], send, ceiling), {"active": 96, "seq": 1})
            exact(
                timed(row["initial"], row["init"][2], ceiling), {"ready": [], "seq": 1}
            )
            counts["calls"] += 2
        if delivered:
            exact(packet["expires"], limit)
            for label in ("direct_accept", "accept"):
                exact(timed(row[label], send, limit), {"seq": seq, "status": "stored"})
            need(row["direct"][2] <= row["accept"][0])
            for label, read in (("direct", "direct_accept"), ("host", "accept")):
                exact(
                    timed(row[label], row[read][2], limit),
                    {"seq": seq, "ready": expected},
                )
            entry["direct_ms"] = row["direct"][2] - row["direct_accept"][0]
            entry["host_ms"] = row["host"][2] - row["accept"][0]
            entry["end_to_end_ms"] = row["host"][2] - start
            counts.update(ready=len(expected), received=1, calls=2)
            finish = row["host"][2]
            for code, amount in focus.items():
                entry["panels"].append(
                    screen(row["screens"][code], code, amount, start, finish, limit)
                )
            if expected:
                exact(
                    timed(row["ack"], finish, limit),
                    {"seq": seq, "removed": len(expected)},
                )
                finish = row["ack"][2]
                counts["calls"] += 1
            if retry and seq not in LOSS:
                exact(
                    timed(row["duplicate"], max(row["repeat"][2], finish), limit),
                    {"seq": seq, "status": "duplicate"},
                )
                exact(
                    timed(row["silence"], row["duplicate"][2], limit),
                    {"seq": seq, "ready": []},
                )
                counts.update(duplicates=1, calls=2)
                finish = row["silence"][2]
            need(finish <= min(c[0] for c in row["truth"]))
        else:
            need(
                not expected
                and not {"host", "direct", "accept", "ack", "silence"} & set(row)
            )
        trace.append(entry)
    removed, more, msg, stored, after, again, ack, final = record["withdrawal"]
    exact(removed[1], {"withdrawn": 1})
    exact(more["state"], state(SCHEDULE[1]))
    exact(msg, seller.compact(old, more, stored[0]))
    exact(timed(stored, removed[2], msg["expires"]), {"seq": 26, "status": "stored"})
    exact(
        timed(after, stored[2], msg["expires"]),
        {
            "seq": 26,
            "ready": [
                {
                    "slot": "s03b11",
                    "sku": "LOC01",
                    "sample_krw": 100000,
                    "use_before_ms": msg["expires"],
                }
            ],
        },
    )
    exact(timed(again, after[2], msg["expires"]), after[1])
    exact(timed(ack, again[2], msg["expires"]), {"seq": 26, "removed": 1})
    exact(timed(final, ack[2], msg["expires"]), {"seq": 26, "ready": []})
    panels = [p for r in trace for p in r["panels"]]
    counts["screens"] = len(panels)
    bounds = {
        k: [min(values), max(values)]
        for k, values in {
            "first_ms": [p[2] for p in panels],
            "visible_ms": [p[3] for p in panels],
            "margin_ms": [p[4] for p in panels],
            **{
                k: [e[k] for e in trace if k in e]
                for k in ("direct_ms", "host_ms", "end_to_end_ms")
            },
        }.items()
    }
    return {"counts": dict(counts), "range": bounds, "trace": trace}


if __name__ == "__main__":
    for repeat in (False, True):
        report = verify(load(repeat), repeat)
        report.pop("trace")
        print(repeat, report)
