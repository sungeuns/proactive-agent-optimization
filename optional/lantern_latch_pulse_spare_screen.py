"""Audit four isolated desktops as three alternative policies for one user."""

import gzip
import json
from collections import Counter
from unittest.mock import patch

from tools.sale_times import unique

from . import lantern_latch_pulse_pace_direct as wire
from . import lantern_latch_pulse_screen_trial as s
from . import lantern_latch_pulse_spare_run as run
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

FILE = run.FILE
PIN = "addbcc78ee02a3e843d5a73fe29a756d55990303d95876aba94dec467eb07133"
ARMS = {
    "primary": ("a",),
    "independent": ("a", "b"),
    "shared": ("shared_a", "shared_b"),
}
LANES = (*ARMS["independent"], *ARMS["shared"])
DEVICES = ("a", "b", "shared")
CASES = (
    "primary",
    "spare",
    "both",
    "offline",
    "opt_out",
    "late_a",
    "race",
    "ack_lost",
    "before_display",
    "two_items",
    "reentry",
    "price",
    "stock",
    "expired",
    "withdraw",
    "denied",
)
H = (102000, 102000)
A = (99000, 102000)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and raw == canonical(doc))
    return doc


def sync(step, boards):
    _, data, last = step["edit"]
    t = len(boards)
    raw = wire.frame("direct", boards, data["at"] // 1000 * 1000, data["until"])
    work = wire.pending(boards)
    exact(sorted(step["sync"]), sorted(DEVICES) if raw else [])
    if raw:
        for key in DEVICES:
            row = step["sync"][key]
            s.clock(last, row["start"], row["end"])
            last = row["end"]
            exact(
                row,
                {
                    "start": row["start"],
                    "end": last,
                    "raw": len(raw),
                    "gzip": len(gzip.compress(raw, compresslevel=6, mtime=0)),
                    "sha256": digest(raw),
                    "reply": s.answer("enrolled" if t == 1 else "updated", t, work),
                },
            )
    return work, last


def attempts(case, panels, work):
    if not work or case in ("offline", "opt_out"):
        return (), None
    if case == "primary":
        return ("a", "shared_a"), "shared_a"
    if case == "spare":
        return ("b", "shared_b"), "shared_b"
    if case == "late_a":
        for primary, backup in (("a", "b"), ("shared_a", "shared_b")):
            need(panels[backup]["first"][2] <= panels[primary]["first"][0])
        return LANES, "shared_b"
    if case == "race":
        for stage in ("first", "retry"):
            jobs = [panels[k][stage] for k in ARMS["shared"]]
            need(max(x[0] for x in jobs) <= min(x[2] for x in jobs))
        selected = [k for k in ARMS["shared"] if panels[k]["first"][1]["cards"]]
        need(len(selected) == 1)
        return LANES, selected[0]
    return ("a", "b", "shared_a"), "shared_a"


def invocation(panel, lane, case, work, t, live, fresh, step, ids):
    first, retry = panel["first"], panel["retry"]
    deadline = step["deadline"]
    s.clock(first[0], first[2], retry[0], retry[2])
    need(retry[0] - first[2] >= 100)
    if case == "expired":
        need(first[0] >= deadline)
    else:
        need(retry[2] < fresh and retry[2] + 700 < deadline)
    primary = lane in ("a", "shared_a")
    decision = s.decision(work, t, live, case, first[0], fresh, deadline)
    if primary and case in ("ack_lost", "before_display"):
        decision["status"] = "uncertain"
    exact(first[1], decision)
    cards = decision["cards"]
    unclaimed = {k: v for k, v in work.items() if k not in {c[0] for c in cards}}
    exact(retry[1], s.decision(unclaimed, t, live, case, retry[0], fresh, deadline))
    exact(retry[1]["cards"], [])
    exact(len(panel["emits"]), int(bool(cards)))
    sent = bool(cards) and not (case == "before_display" and primary)
    exact(len(panel["notify"]), int(sent))
    if not cards:
        return {}
    label = ",".join(f"{k}={amount}" for k, amount, _ in cards)
    at, key, limit = panel["emits"][0]
    s.clock(first[0], at, first[2])
    exact(key, label)
    quotes = [step["carts"][k][1] for k, _, _ in cards]
    exact(
        limit,
        min(
            deadline - 700,
            min(q["at"] + 1600 for q in quotes),
            min(q["until"] - 700 for q in quotes),
        ),
    )
    need(at < limit)
    if sent:
        call = panel["notify"][0]
        s.clock(at, call["at"], first[2])
        need(call["at"] < limit)
        number = call["id"]
        exact(call, {"at": call["at"], "key": label, "id": number})
        need(type(number) is int and 0 < number < 2**32)
        token = (panel["screen"], number)
        need(token not in ids)
        ids.add(token)
    return {k: [t, value, origin, decision["status"]] for k, value, origin in cards}


def observe(panels, case, step, work, clocks, claims, ids, index, t):
    live, fresh, ready = clocks
    chosen, winner = attempts(case, panels, work)
    shown = {}
    last = gap = 0
    durations = []
    for j, lane in enumerate(LANES):
        panel = panels[lane]
        exact(panel["screen"], (j + index) % 4)
        samples = panel["samples"]
        s.clock(ready, samples[0][0], samples[0][2])
        required = {"notify", "emits", "samples", "screen"}
        if lane in chosen:
            required.update(("first", "retry"))
            device = lane if lane in DEVICES else "shared"
            valid = work if device != "shared" or winner == lane else {}
            handoffs = invocation(panel, lane, case, valid, t, live, fresh, step, ids)
            claims[device].update(handoffs)
            spans, interval, unknown = s.periods(
                samples, panel["first"][0], panel["retry"][0], live
            )
        else:
            exact(panel["notify"], [])
            exact(panel["emits"], [])
            need(samples[-1][0] - samples[0][2] >= 200)
            prev = end = samples[0][0]
            interval = unknown = 0
            for start, label, stop in samples:
                s.clock(end, start, stop)
                exact(label, "blank")
                interval = max(interval, stop - prev)
                prev, end = start, stop
            spans = {k: [] for k in s.SKUS}
        exact(sorted(panel), sorted(required))
        gap = max(gap, interval)
        last = max(last, samples[-1][2])
        durations.extend(v["ms"] for values in spans.values() for v in values)
        shown[lane] = (spans, unknown)
    need(gap <= 100)
    exact(step["claims"], claims)
    return shown, last, gap, durations


def grade(doc):
    exact(sorted(doc), ["after", "before", "cases", "sources", "templates"])
    exact(run.CASES, CASES)
    exact(run.LANES, LANES)
    exact(run.DEVICES, DEVICES)
    exact(run.SKUS, s.SKUS)
    exact(run.CAPS, dict.fromkeys(s.SKUS, s.CAP))
    exact(run.SERIES, s.SERIES)
    exact((run.old.gate.MARGIN, run.old.gate.WINDOW), (700, 1600))
    exact(doc["sources"], run.sources())
    exact(doc["before"], {"orders": 0, "sessions": doc["before"]["sessions"]})
    s.clock(doc["before"]["sessions"])
    exact(doc["after"], doc["before"])
    exact(len(doc["templates"]), 4)
    for template in doc["templates"]:
        exact(sorted(template.values()), sorted([*run.old.PANELS, "blank"]))
        need(all(len(k) == 64 and bytes.fromhex(k).hex() == k for k in template))
    ids = set()
    durations = []
    cases = {}
    last = states = carts = gap = frames = unknown = 0
    for index, (case, item) in enumerate(zip(CASES, doc["cases"], strict=True)):
        exact(item, {"case": case, "steps": item["steps"]})
        schedule = (H, (99000, 98000) if case == "two_items" else A)
        if case == "reentry":
            schedule *= 2
        boards = []
        claims = {key: {} for key in DEVICES}
        counts = cases[case] = {arm: Counter() for arm in ARMS}
        for t, (step, totals) in enumerate(
            zip(item["steps"], schedule, strict=True), 1
        ):
            states += 1
            data = s.edit(step["edit"], last, totals)
            boards.append(dict(zip(s.SKUS, totals, strict=True)))
            work, last = sync(step, boards)
            if t == 1:
                exact(sorted(step), ["edit", "sync"])
                continue
            expected = {"edit", "sync", "deadline", "carts", "screens", "claims"}
            if case in ("price", "stock"):
                expected.add("override")
            if case == "withdraw":
                expected.add("withdraw")
            exact(sorted(step), sorted(expected))
            exact(step["deadline"], data["until"])
            with patch.object(s, "ARMS", DEVICES):
                clocks = s.carts(step | {"steps": [step]}, boards, case, last)
            live = clocks[0]
            carts += len(live)
            panels = step["screens"]
            exact(sorted(panels), sorted(LANES))
            shown, last, interval, ms = observe(
                panels, case, step, work, clocks, claims, ids, index, t
            )
            gap = max(gap, interval)
            durations.extend(ms)
            frames += sum(len(v["samples"]) for v in panels.values())
            unknown += sum(item[1] for item in shown.values())
            for name, lanes in ARMS.items():
                out = counts[name]
                out["calls"] += sum(len(panels[k]["notify"]) for k in lanes)
                out["attempts"] += 2 * sum("first" in panels[k] for k in lanes)
                for sku in s.SKUS:
                    eligible = (
                        sku in work
                        and case not in ("withdraw", "denied", "expired")
                        and work[sku]["total"] == live[sku]
                    )
                    spans = [span for lane in lanes for span in shown[lane][0][sku]]
                    requested = any(
                        any(
                            pair.split("=")[0] == sku for pair in call["key"].split(",")
                        )
                        for lane in lanes
                        for call in panels[lane]["notify"]
                    )
                    result = s.score(
                        spans,
                        data["until"],
                        eligible,
                        requested,
                        sum(shown[k][1] for k in lanes),
                    )
                    out.update(result)
                    out["zero"] += int(eligible and not spans)
                    out["failed_single"] += int(eligible and not result["single"])
    return {
        "cases": cases,
        "states": states,
        "carts": carts,
        "calls": len(ids),
        "frames": frames,
        "unknown": unknown,
        "max_gap": gap,
        "duration": [min(durations), max(durations)] if durations else [],
        "arms": {
            name: {
                k: sum(row[name][k] for row in cases.values())
                for k in cases[CASES[0]][name]
            }
            for name in ARMS
        },
    }


if __name__ == "__main__":
    print(
        json.dumps(
            {k: v for k, v in grade(read()).items() if k != "cases"}, sort_keys=True
        )
    )
