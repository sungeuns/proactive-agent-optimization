"""Audit the two submissions and independently sampled displays for each sale."""

import json
from collections import Counter

from . import lantern_latch_receipt_run as run
from . import lantern_latch_receipt_worker as worker
from .lantern_latch_return_trial import (
    CAP,
    FOCUS,
    PANELS,
    ROOT,
    answer,
    base,
    canonical,
    exact,
    load,
    measured,
    merchant,
    need,
    reference,
    sprint,
    store,
    timed,
)

FILE = ROOT / "results/measured/lantern-latch-receipt.json"
PIN = "b48fab489d790027670b26746649f9cf0b00f2a7cd17864138bc1bc41e633b2f"
ARMS = ("once", "after", "owner_once", "owner_after")
CASES = (
    "normal",
    "caller_before",
    "caller_after",
    "caller_done",
    "owner_before",
    "owner_after",
    "withdraw",
    "expired",
) * 2
CONTROLS = ("withdraw", "expired")
SOURCES = (
    "research/lantern-latch-receipt-plan.ko.md",
    "optional/lantern_latch_receipt_run.py",
    "optional/lantern_latch_receipt_worker.py",
    "tools/lantern_latch_receipt.py",
)


def read():
    raw = FILE.read_bytes()
    exact(base.digest(raw), PIN)
    doc = json.loads(raw)
    need(raw == canonical(doc))
    return doc


def header(doc):
    exact(run.ARMS, ARMS)
    exact(run.CASES, CASES)
    exact(worker.POLICIES, ARMS)
    exact(worker.LEASE, 570)
    exact(doc["sources"], run.sources())
    for name in SOURCES:
        exact(doc["sources"][name], base.digest((ROOT / name).read_bytes()))
    prior = load()
    for key in ("activation", "store", "before"):
        exact(doc[key], prior[key])
    for key in ("after", "reference_before", "reference_after"):
        exact(doc[key], doc["before"])
    exact(len(doc["templates"]), len(ARMS))
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    runtime = doc["runtime"]
    exact(sorted(runtime), ["device", "python", "sqlite"])
    exact(runtime["device"], "python -I -B")
    for key in ("python", "sqlite"):
        numbers = runtime[key].split(".")
        need(len(numbers) == 3 and all(n.isdigit() for n in numbers))


def devices(records, earliest, result):
    exact(sorted(records), sorted(ARMS))
    for key in ARMS:
        record = records[key]
        exact(timed(record, earliest, record[2] + 1), result)
        earliest = record[2]
    return earliest


def sale(i, row, controls, previous, last):
    packets, prices = [], []
    first = 2 * i + 1
    exact(len(row["steps"]), 2)
    for j, (step, cfg) in enumerate(zip(row["steps"], run.schedule(i), strict=True)):
        control = controls[2 * i + j]
        packet, amounts = measured(step, cfg, previous, last, control)
        exact(packet["seq"], first + j)
        packets.append(packet)
        prices.append(amounts[FOCUS])
        previous, last = packet, step["notice"][2]
        if not j:
            last = devices(row["init"], last, answer("started", first))
    exact(prices, [102000, 99000])
    price = prices[-1]
    need(prices[0] > CAP >= price)
    seq = first + 1
    pending = {"since": first, "through": seq, "origin": seq, "total": price}
    last = devices(row["sync"], last, answer("advanced", seq, pending))
    closed = row["case"] == "withdraw"
    need(("withdraw" in row) == closed)
    if closed:
        last = devices(row["withdraw"], last, answer("withdrawn", seq))
    # The live comparison cart is read concurrently with publishing and display.
    exact(reference(row["cart"], cfg, FOCUS, step["edit"][2], packet["expires"]), price)
    exact(
        row["cart"][1]["cart"], control["truth"][store.SAMPLES.index(FOCUS)][1]["cart"]
    )
    return packets, price, last


def authorize(data, packets, event, earliest, totals):
    checks = timed(data["checks"], earliest, data["before"][0] + 1)
    need(
        checks
        and data["checks"][0]
        <= checks[0]["at"]
        <= checks[-1]["end"]
        <= data["checks"][2]
    )
    sprint.verify_costs(checks, packets[-1]["state"], data["checks"][0], 0)
    totals.update(carts=len(checks), calls=sum(len(c["sizes"]) for c in checks))
    before = timed(data["before"], data["checks"][2], data["issued"][0] + 1)
    need(before["agrees"] is True and type(before["sql"]) is int and before["sql"] > 0)
    proof = timed(data["issued"], data["before"][2], event["expires"])
    exact(proof, merchant.authorize(packets, checks, data["issued"][0]))
    exact(proof["expires"], event["expires"])
    final = timed(data["final"], data["issued"][2], proof["expires"])
    need(final["agrees"] is True and type(final["sql"]) is int and final["sql"] > 0)
    return proof


def periods(samples, first, retry, deadline, price):
    """Only a sampled blank separates appearances. Unknown pixels break duration."""
    need(samples and samples[0][2] <= first and samples[0][1] == "blank")
    need(samples[-1][0] >= max(deadline + 100, retry + 750))
    need(samples[-1][1] == "blank")
    last = end = samples[0][0]
    visible, begin = None, None
    spans = []
    gap = unknown = 0
    for start, label, stop in samples:
        need(type(start) is type(stop) is int and end <= start <= stop)
        gap = max(gap, stop - last)
        need(gap <= 100)
        last, end = start, stop
        if label == "blank":
            if visible is not None:
                spans.append(visible | {"cleared": stop})
            visible = begin = None
        elif label == "unknown":
            unknown += 1
            begin = None
        else:
            need(label in PANELS and start >= first)
            if visible is None:
                visible = {"first": stop, "ms": 0, "wrong": False}
            if label != str(price):
                visible["wrong"] = True
                begin = None
            elif begin is None:
                begin = stop
            else:
                visible["ms"] = max(visible["ms"], start - begin)
    return spans, gap, unknown


def response(result, proof, notified, at):
    status = result["status"]
    need(
        status
        in ("accepted", "uncertain", "expired", "withdrawn", "empty", "stale", "denied")
    )
    if status == "expired":
        need(at >= proof["expires"])
    if status == "stale":
        need(at >= proof["checked"] + 350)
    if notified:
        exact(status, "accepted")
    origin = None if status in ("empty", "withdrawn") else proof["origin"]
    exact(result, {"status": status, "origin": origin, "through": proof["seq"]})


def identify(ready, arm, seen):
    caller, owner = ready["requester"], ready["renderer"]
    exact(ready, {"stage": "ready", "requester": caller, "renderer": owner})
    need((caller != owner) == arm.startswith("owner_"))
    for pid in (caller, owner):
        need(type(pid) is int and pid > 1 and pid not in seen)
    seen.update((caller, owner))
    return caller, owner


def attempt(record, arm, screen, proof, earliest, fault, pids, ids):
    """Check actual failure position and process, independent of screen outcomes."""
    exact(record["screen"], screen)
    start, end, trace = record["start"], record["end"], record["trace"]
    need(type(start) is type(end) is int and earliest <= start <= end)
    caller, owner = identify(record["ready"], arm, pids)
    target, _, point = fault.partition("_")
    died = caller if target == "caller" else owner
    code = {"before": 71, "after": 72, "done": 73, "": 0}[point]
    terminated = code != 0 and died == owner
    exact(record["exit"], code if terminated else 0)
    stages = [e["stage"] for e in trace]
    if code:
        expected = ["before", "notified"]
        expected.insert(1 if point == "before" else 2, "exit")
        if terminated:
            expected = expected[: expected.index("exit") + 1]
        else:
            expected.append("result")
        exact(stages, expected)
    else:
        need(stages in (["result"], ["before", "notified", "result"]))
    last = start
    for event in trace:
        at = event["at"]
        need(type(at) is int and last <= at <= end)
        stage = event["stage"]
        if stage == "before":
            exact(event, {"stage": stage, "at": at})
        elif stage == "notified":
            identifier = event["id"]
            need(type(identifier) is int and 0 < identifier < 2**32)
            need((screen, identifier) not in ids)
            ids.add((screen, identifier))
            exact(event, {"stage": stage, "at": at, "id": identifier})
            need(proof["checked"] <= at < proof["checked"] + 350)
            need(at + 620 < proof["expires"])
        elif stage == "exit":
            exact(event, {"stage": stage, "at": at, "pid": died, "code": code})
            if point == "after":
                need(at >= last + 84)
        else:
            result = event["result"]
            exact(event, {"stage": "result", "at": at, "result": result})
            response(result, proof, "notified" in stages, at)
        last = at
    return int("notified" in stages)


def receipts(row, arm, calls):
    """Check the origin of receipts that are returned without another call."""
    result = Counter()
    for index, data in enumerate(row["rounds"]):
        end = data["arms"][arm]["trace"][-1]
        if end["stage"] == "exit":
            continue
        status = end["result"]["status"]
        need((status == "withdrawn") == (row["case"] == "withdraw"))
        if status == "accepted" and not calls[index]:
            need(index == 1 and calls[0] and arm.endswith("once"))
        if status == "empty":
            need(index == 1 and calls[0] and arm.endswith("after"))
        if status == "uncertain":
            need(arm.endswith("once"))
        result[status] += 1
    return result


def score(spans, calls, deadline, eligible, unknown):
    """A timely screen, a notification ID and a clean single appearance differ."""
    timely = sum(
        1
        for p in spans
        if not p["wrong"] and p["ms"] >= 420 and p["cleared"] < deadline
    )
    shown = len(spans)
    return {
        "eligible": int(eligible),
        "controls": int(not eligible),
        "notifications": sum(calls),
        "retry_notifications": calls[1],
        "extra_notifications": int(sum(calls) > 1),
        "appearances": shown,
        "duplicates": max(0, shown - 1),
        "timely": timely,
        "single": int(eligible and shown == timely == 1),
        "missed": int(eligible and not timely),
        "silent": int(not eligible and shown == 0 and not unknown and not any(calls)),
        "wrong": sum(p["wrong"] for p in spans),
        "late": sum(p["cleared"] >= deadline for p in spans),
        "short": sum(p["ms"] < 420 for p in spans),
        "unknown_frames": unknown,
    }


def grade(doc):
    header(doc)
    controls = doc["reference"]
    exact(len(controls), len(CASES) * 2)
    counts = {k: Counter() for k in ARMS}
    by_case = {name: {k: Counter() for k in ARMS} for name in CASES}
    by_scope = {name: {k: Counter() for k in ARMS} for name in ("caller", "owner")}
    returned = {k: Counter() for k in ARMS}
    pids, ids = set(), set()
    totals = Counter()
    visible = []
    last, previous, gap = 0, None, 0
    for i, (row, name) in enumerate(zip(doc["rows"], CASES, strict=True)):
        scope = name.partition("_")[0]
        exact(row["case"], name)
        exact(len(row["rounds"]), 2)
        exact(sorted(row["samples"]), sorted(ARMS))
        packets, price, last = sale(i, row, controls, previous, last)
        need(
            all(
                v and last <= v[0][0] <= row["rounds"][0]["checks"][0]
                for v in row["samples"].values()
            )
        )
        previous = packets[-1]
        event = row["steps"][-1]["notice"][1]
        exact(
            [[old, new] for lo, hi, old, new in event["drops"] if lo <= FOCUS <= hi],
            [[102000, price]],
        )
        deadline = event["expires"]
        eligible = name not in CONTROLS
        calls = {k: [] for k in ARMS}
        starts = {k: [] for k in ARMS}
        for r, data in enumerate(row["rounds"]):
            retry_expired = name == "expired" and r == 1
            if retry_expired:
                exact(sorted(data), ["arms"])
            else:
                proof = authorize(data, packets, event, last, totals)
                exact(
                    [
                        [high, total]
                        for lo, hi, high, total in proof["prices"]
                        if lo <= FOCUS <= hi
                    ],
                    [[price, price]],
                )
                last = data["final"][2]
            exact(sorted(data["arms"]), sorted(ARMS))
            fault = name if r == 0 and name not in (*CONTROLS, "normal") else "none"
            earliest = last
            if r:
                earliest = max(last, max(v[0] for v in starts.values()) + 740)
            for j, arm in enumerate(ARMS):
                record = data["arms"][arm]
                start = record["start"]
                if name == "expired":
                    need(start >= deadline)
                else:
                    need(
                        proof["checked"] <= start < proof["checked"] + 350
                        and start + 620 < deadline
                    )
                starts[arm].append(start)
                calls[arm].append(
                    attempt(record, arm, (i + j) % 4, proof, earliest, fault, pids, ids)
                )
                last = max(last, record["end"])
            if fault != "none":
                totals.update(exits=len(ARMS))
        for arm, samples in row["samples"].items():
            returned[arm].update(receipts(row, arm, calls[arm]))
            spans, interval, unknown = periods(samples, *starts[arm], deadline, price)
            gap = max(gap, interval)
            last = max(last, samples[-1][2])
            visible.extend(span["ms"] for span in spans)
            tally = score(spans, calls[arm], deadline, eligible, unknown)
            counts[arm].update(tally)
            by_case[name][arm].update(tally)
            if scope in by_scope:
                by_scope[scope][arm].update(tally)
    # Control carts were collected in a second store after every display.
    for control in controls:
        edit = control["edit"]
        change = timed(edit, last, min(c[0] for c in control["truth"]) + 1)
        need(edit[0] <= change["done"] <= edit[2] + 1)
        last = max(c[2] for c in control["truth"])
    return {
        "cases": len(CASES),
        "states": len(controls),
        "controls": len(controls) * len(store.SAMPLES),
        "children": len(pids),
        "notifications": len(ids),
        "checks": dict(totals),
        "gap_ms": gap,
        "visible_ms": [min(visible), max(visible)] if visible else [],
        "arms": counts,
        "returned": returned,
        "by_scope": by_scope,
        "by_case": by_case,
    }


if __name__ == "__main__":
    report = grade(read())
    del report["by_case"]
    print(json.dumps(report, sort_keys=True))
