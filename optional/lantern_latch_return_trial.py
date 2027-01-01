"""Replay independent WooCommerce carts and verify each resumed desktop's trace."""

import json
from collections import Counter
from itertools import pairwise

from . import lantern_latch_return as lab
from .lantern_latch_gap import (
    CAP,
    FOCUS,
    PANELS,
    ROOT,
    SLOT,
    base,
    merchant,
    need,
    route,
    seller,
    sprint,
    wire,
)
from .lantern_latch_run import lab as store
from .lantern_latch_trial import (
    blank,
    canonical,
    exact,
    frames,
    load,
    reference,
    state,
    timed,
)

FILE = ROOT / "results/measured/lantern-latch-return.json"
PIN = "41025130a631359b6ba847bebe314ead6bcaa09c106495903f63fd0587f6b2e2"
ARMS = ("html_now", "json_now", "html_history", "json_history")


def read():
    raw = FILE.read_bytes()
    need(base.digest(raw) == PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def episode(values, first):
    """Walk observed cart transitions in order, without consulting any reader."""
    origin = None
    for seq, (old, value) in enumerate(pairwise(values), first + 1):
        if value > CAP:
            origin = None
        elif old > CAP:
            origin = seq
    return origin


def measured(step, cfg, prev, last, control):
    edit, full, notice = (step[k] for k in ("edit", "full", "notice"))
    change = timed(edit, last, full[0] + 1)
    exact(change["ids"], [1, 2, 3, 4])
    need(edit[0] <= change["done"] <= edit[2] + 1)
    packet, meta = timed(full, edit[2], edit[0] + 5000)
    exact(packet["state"], state(cfg))
    need(full[0] <= packet["at"] <= full[2] < packet["expires"] <= meta["until"] * 1000)
    need(meta["queries"] and all(route.number(n) for n in meta["queries"]))
    event = timed(notice, full[2], packet["expires"])
    exact(event, seller.compact(prev, packet, notice[2]))
    exact(control["snapshot"], packet["state"])
    exact(control["edit"][1]["ids"], [1, 2, 3, 4])
    end = max(x[2] for x in control["truth"]) + 1
    amounts = {
        code: reference(x, cfg, code, control["edit"][2], end)
        for code, x in zip(store.SAMPLES, control["truth"], strict=True)
    }
    return packet, amounts


def requests(row, packets, paths, last, stats):
    """Test both price-only documents and both histories against every delivery area sampled."""
    expected = lab.payload(row["steps"])
    exact(sorted(row["requests"]), sorted(ARMS))
    end = last
    first, current = packets[0]["seq"], packets[-1]["seq"]
    for arm in ARMS:
        start, arrival, sent, stop, size, digest, kind = row["requests"][arm]
        need(last <= start <= arrival <= sent <= stop and 24 <= sent - arrival <= 100)
        raw = expected[arm]
        media = "text/html" if arm.startswith("html") else "application/json"
        exact([size, digest, kind], [len(raw), base.digest(raw), media])
        doc = wire.resume.read(lab.normalize(arm, raw))
        history = arm.endswith("history")
        lo = first if history else current
        exact({k: doc[k] for k in wire.f.HEAD.split()}, seller.head(packets[-1]))
        exact(doc["first"], lo)
        for code, prices in paths.items():
            # No dependency on the agent's binary search or the seller's stack.
            # Each retained point must beat every price observed after it.
            matching = [
                pts for left, right, pts in doc["peaks"] if left <= code <= right
            ]
            wanted = [
                [first + j, value]
                for j, value in enumerate(prices)
                if first + j >= lo and value > max(prices[j + 1 :], default=0)
            ]
            exact(matching, [wanted])
        stats["bytes"][arm] += size
        stats["round_trip"].append(stop - start)
        end = max(end, stop)
    return end


def marked(row, arms, granted, origin, price, i, first, start, proof, stats):
    display = row["display"]
    began = display["start"]
    need(timed(row["final"], start, began + 1)["agrees"] is True)
    exact(sorted(display["arms"]), sorted(ARMS))
    limit = proof["expires"] if proof else began + 900
    latest = began
    for j, key in enumerate(ARMS):
        arm = display["arms"][key]
        exact(arm["screen"], (j - i) % 4)
        exact(arm["amount"], price if key in arms else None)
        at, samples = arm["sent"], arm["samples"]
        need(began <= at <= began + 50)
        if arm["amount"] is None:
            blank(samples, at, limit)
            stats["decisions"][key]["missed" if granted else "silent"] += 1
        else:
            need(
                granted
                and proof["checked"] <= at < proof["checked"] + 350
                and at + 690 < limit
            )
            trace = frames(
                [
                    at,
                    [
                        [a, "exact" if label == str(price) else label, b]
                        for a, label, b in samples
                    ],
                ],
                began,
                limit,
            )
            need(trace["ok"] == 1 and trace["gap"] <= 100)
            stats["decisions"][key]["displayed"] += 1
            event = row["steps"][origin - first]["edit"][1]["done"]
            stats["pixels"][key].append(
                (trace["first"] - event, trace["visible"], limit - trace["cleared"])
            )
        latest = max(latest, samples[-1][2])
    return latest


def authorize(row, packets, origin, arms, last, price, stats):
    """Verify a shared proof and independent, one-shot decisions from each inbox."""
    keys = {"checks", "before", "issued", "accept", "host", "again"}
    if not arms:
        need(not keys.intersection(row))
        return last, None
    for op in ("accept", "host", "again"):
        exact(sorted(row[op]), sorted(arms))
    idx = origin - packets[0]["seq"]
    event = row["steps"][idx]["notice"][1]
    for name in arms:
        exact(
            timed(row["accept"][name], last, event["expires"]),
            {"seq": origin, "status": "stored"},
        )
    accepted = max(x[2] for x in row["accept"].values())
    checks = timed(row["checks"], accepted, row["before"][0] + 1)
    need(row["checks"][0] <= checks[0]["at"] <= checks[-1]["end"] <= row["checks"][2])
    sprint.verify_costs(checks, packets[-1]["state"], row["checks"][0], 0)
    stats["checks"].update(
        carts=len(checks), calls=sum(len(x["sizes"]) for x in checks)
    )
    need(timed(row["before"], row["checks"][2], row["issued"][0] + 1)["agrees"] is True)
    proof = timed(row["issued"], row["before"][2], event["expires"])
    exact(proof, merchant.authorize(packets[idx - 1 :], checks, row["issued"][0]))
    deadline = proof["expires"]
    began = row["display"]["start"]
    need(began + 715 < deadline <= event["expires"] and began < proof["checked"] + 350)
    result = {"origin": origin, "seq": packets[-1]["seq"], "ready": []}
    ready = [
        {
            "slot": SLOT,
            "sku": "LOC01",
            "sample_krw": price,
            "use_before_ms": deadline,
            "start_before_ms": min(proof["checked"] + 350, deadline),
        }
    ]
    for arm in arms:
        exact(
            timed(row["host"][arm], row["issued"][2], began + 1),
            result | {"ready": ready},
        )
        exact(timed(row["again"][arm], row["host"][arm][2], began + 1), result)
        stats["verified"]["empty_second_take"] += 1
    return max(x[2] for x in row["again"].values()), proof


def answer(status, seq, pending=None):
    return {"status": status, "seq": seq, "pending": pending, "may_display": False}


def restarted(row, op, earliest, bodies, expected, stats):
    calls = row[op]
    exact(sorted(calls), sorted(ARMS))
    seq = row["steps"][0]["full"][1][0]["seq"]
    end = earliest
    for arm, record in calls.items():
        result = timed(record, earliest, record[2] + 1)
        pid = result["pid"]
        need(type(pid) is int and pid > 0 and pid not in stats["pids"])
        stats["pids"].add(pid)
        info = {"pid": pid, "isolated": True, "result": expected[arm]}
        if op == "withdraw":
            info.update(
                input={},
                body_sha256=None,
                inbox={"withdrawn": 1},
                inbox_input={"slot": SLOT},
            )
        else:
            raw = lab.normalize(arm, bodies[arm])
            info["body_sha256"] = base.digest(raw)
            if op == "init":
                watch = {"code": FOCUS, "cap": CAP}
                head = {"series": "ShopTrial", "item": 10, "sku": "LOC01", "seq": seq}
                info.update(
                    input=watch
                    | {
                        "expected": seq,
                        "mode": "current" if arm.endswith("_now") else "history",
                    },
                    inbox_input=head | {"watches": [watch | {"slot": SLOT}]},
                    inbox={"seq": seq, "active": 1},
                )
                baseline = wire.resume.read(raw)
                exact({k: baseline[k] for k in wire.f.HEAD.split()}, head)
                exact(baseline["first"], seq)
            else:
                info["input"] = {"expected": seq + len(row["steps"]) - 1}
        exact(result, info)
        stats["elapsed"].setdefault(op, []).append(record[2] - record[0])
        end = max(end, record[2])
    return end


def outcomes(stats):
    def bounds(values):
        return [min(values), max(values)] if values else []

    return {
        "cases": len(lab.CASES),
        "states": stats["states"],
        "controls": stats["states"] * len(store.SAMPLES),
        "eligible": stats["eligible"],
        "decisions": {k: dict(v) for k, v in stats["decisions"].items()},
        "checks": dict(stats["checks"]),
        "public_bytes": dict(stats["bytes"]),
        "http_ms": bounds(stats["round_trip"]),
        "children": len(stats["pids"]),
        "verified": dict(stats["verified"]),
        "child_ms": {k: bounds(v) for k, v in stats["elapsed"].items()},
        "screen_ms": {
            k: [bounds(col) for col in zip(*v, strict=True)]
            for k, v in stats["pixels"].items()
        },
    }


def verify(doc):
    exact(lab.ARMS, ARMS)
    exact(doc["sources"], lab.sources())
    prev = load()
    for k in ("activation", "store", "before"):
        exact(doc[k], prev[k])
    for k in ("after", "reference_before", "reference_after"):
        exact(doc[k], doc["before"])
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*PANELS, "blank"]))
    runtime = doc["runtime"]
    exact(sorted(runtime), ["device", "python", "sqlite"])
    exact(runtime["device"], "python -I -B")
    need(
        all(
            runtime[k].count(".") == 2
            and all(n.isdigit() for n in runtime[k].split("."))
            for k in ("python", "sqlite")
        )
    )
    stats = {
        "pids": set(),
        "bytes": Counter(),
        "round_trip": [],
        "elapsed": {},
        "decisions": {k: Counter(displayed=0, missed=0, silent=0) for k in ARMS},
        "checks": Counter(),
        "verified": Counter(),
        "pixels": {k: [] for k in ARMS},
        "states": 0,
        "eligible": 0,
    }
    controls = iter(doc["reference"])
    last, prev = 0, None
    for i, (row, (name, fees)) in enumerate(zip(doc["rows"], lab.CASES, strict=True)):
        exact(row["case"], name)
        packets, prices = [], {k: [] for k in store.SAMPLES}
        closed = name == "withdraw"
        need(("withdraw" in row) == closed)
        first = stats["states"] + 1
        for j, (step, cfg) in enumerate(
            zip(row["steps"], lab.schedule(i), strict=True)
        ):
            ref = next(controls)
            packet, totals = measured(step, cfg, prev, last, ref)
            stats["states"] += 1
            exact(packet["seq"], stats["states"])
            for k, v in totals.items():
                prices[k].append(v)
            prev = packet
            packets.append(packet)
            last = step["notice"][2]
            if j == 0:
                last = restarted(
                    row,
                    "init",
                    last,
                    lab.payload([step]),
                    dict.fromkeys(ARMS, answer("started", first)),
                    stats,
                )
            if closed and j == 1:
                last = restarted(
                    row,
                    "withdraw",
                    last,
                    {},
                    dict.fromkeys(ARMS, answer("withdrawn", first)),
                    stats,
                )
        seq = stats["states"]
        values = prices[FOCUS]
        exact(values, [95000 + fee for fee in fees])
        price = values[-1]
        origin = episode(values, first)
        expired = name == "expired"
        if expired:
            need(origin is not None)
            last = max(last, packets[-1]["expires"])
        granted = origin is not None and not closed and not expired
        stats["eligible"] += int(granted)
        exact(
            reference(row["cart"], cfg, FOCUS, step["edit"][2], row["final"][0] + 1),
            price,
        )
        exact(
            row["cart"][1]["cart"], ref["truth"][store.SAMPLES.index(FOCUS)][1]["cart"]
        )
        last = requests(row, packets, prices, last, stats)
        bodies = lab.payload(row["steps"])
        responses = {}
        found = {}
        for arm in ARMS:
            history = arm.endswith("history")
            hit = origin is not None if history else values[0] > CAP >= price
            pending = None
            if hit and not closed:
                need(origin is not None)
                pending = {
                    "since": first,
                    "through": seq,
                    "origin": origin if history else None,
                    "total": price,
                }
                found[arm] = origin
            responses[arm] = (
                answer("withdrawn", first)
                if closed
                else answer("advanced", seq, pending)
            )
        last = restarted(row, "sync", last, bodies, responses, stats)
        retry = name in ("first", "expired")
        need(("retry" in row) == retry)
        if retry:
            expected = {k: v | {"status": "duplicate"} for k, v in responses.items()}
            last = restarted(row, "retry", last, bodies, expected, stats)
            stats["verified"]["recovered_pending"] += len(found)
        for op in ("lookup", "ack"):
            need((op in row) == bool(found))
        if found:
            exact(row["lookup"], found)
            exact(sorted(row["ack"]), sorted(found))
        delivered = found if granted else {}
        last, proof = authorize(row, packets, origin, delivered, last, price, stats)
        last = marked(
            row, delivered, granted, origin, price, i, first, last, proof, stats
        )
        if closed:
            stats["verified"]["withdrawn_silent"] += len(ARMS)
        if expired:
            stats["verified"]["expired_silent"] += len(ARMS)
        if found:
            for key in found:
                record = row["ack"][key]
                exact(timed(record, last, record[2] + 1), answer("acked", seq))
            last = max(x[2] for x in row["ack"].values())
        replay = answer("withdrawn", first) if closed else answer("duplicate", seq)
        last = restarted(
            row, "replay", last, bodies, dict.fromkeys(ARMS, replay), stats
        )
        stats["verified"]["empty_replay"] += len(ARMS)
    need(next(controls, None) is None)
    return outcomes(stats)


if __name__ == "__main__":
    print(verify(read()))
