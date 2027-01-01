"""Regrade the timed packing edit experiment offline from independent cart and display samples."""

import hashlib
import json
import re
from pathlib import Path

from . import handoff_evidence as old
from . import notice_check as frames

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/settle-live.json"
RELEASE = ROOT / "results/settle-release.json"
SNAP = ROOT / "results/measured/settle-control.zip"
MODES = ("plain", "pace", "html", "data", "guard")
CASES = {
    "steady": ("000000", 0, 0),
    "urgent": ("000000", 0, 0),
    "raise": ("000100", 450, 750),
    "waive": ("100000", 450, 750),
    "block": ("000111", 450, 750),
    "open": ("111000", 450, 750),
    "slow": ("000100", 1000, 1300),
    "short": ("000100", 1000, 550),
    "late": ("000100", 450, 750),
    "lost": ("000100", 450, 0),
    "cancel": ("000000", 450, 750),
    "long": ("000100", 1000, 2200),
}
check, number, same, best = old.require, old.number, old.same, old.best


def signature(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(r, previous, end, facts, width):
    case = r["case"]
    bits, offset, estimate = facts
    flags = ({"marked"} if estimate else set()) | (
        {"save", "clear"} if offset else set()
    )
    check(
        set(r)
        == (frames.FIELDS - {"events"})
        | {"launch", "server"}
        | flags
        | ({"sent", "closed"} if r["delivered"] else set())
    )
    same(r["restart"], old.DONE)
    sums = [100000 + 2200 * int(b) for b in bits]
    same(r["before"], sums[:3])
    same(r["actual"], sums[3:])
    start = number(r["start"], previous, end - 7000)
    t = number(r["launch"], start + 74, end - 7000)
    origin = number(r["origin"], t, end - 7000)
    same(r["until"], origin + 100 + width)
    answer = number(r["answered"], origin, end - 7000)
    attempt = number(r["attempt"], answer + 150, end - 7000)
    dismissed = number(r["dismissed"], attempt + 115, end - 7000)
    if offset:
        left, right = r["save"]
        number(left, t + offset, dismissed)
        number(right, left, dismissed)
        number(r["clear"], right, dismissed)
        if estimate:
            mark = number(r["marked"], t + (300 if case == "late" else 0), left)
            if case != "late":
                check(mark <= r["server"][0][0])
        return left, right
    return None, None


def guidance(r, facts):
    bits, _, estimate = facts
    mode = r["mode"]
    t = r["launch"]
    start, finish, rows = r["server"][0]
    same(sorted(pair[0] for pair in rows), [10, 11, 12])
    targets = [10 + i for i in range(3) if bits[i] != bits[i + 3]] or [10]
    waits = []
    for key, value in rows:
        number(key, 10, 12)
        if (
            mode in ("plain", "pace")
            or key not in targets
            or not estimate
            or r["marked"] > finish + 1
            or r["clear"] < start
        ):
            same(value, 0)
        elif value == 0 and (r["marked"] >= start or r["clear"] <= finish + 1):
            number(value, 0, 0)
        else:

            def cost(at):
                return min(1501, max(1, t + estimate - at))

            waits.append(number(value, cost(finish + 1), cost(start - 1)))
    check(len(set(waits)) < 2)
    return max(waits, default=0)


def wire(r, left, right, facts):
    logs = r["traffic"]
    server = r["server"]
    n = len(logs)
    check(n in (2, 3, 4, 5))
    mode = r["mode"]
    pause = guidance(r, facts)
    selection = (
        best(r["actual"]) if right and right <= server[1][0] else best(r["before"])
    )
    cursor = r["launch"]
    fee = None
    clear = None
    for i, (route, packet, exchange) in enumerate(
        zip(old.ROUTES[:n], logs, server, strict=True)
    ):
        start, finish, info = exchange
        number(start, cursor, r["answered"])
        number(finish, start, r["answered"])
        cursor = number(packet["time"], finish, r["answered"])
        active = route in ("address", "confirm")
        quote = None
        if i in (3, 4):
            item, fee = packet["quote"]
            same(item, 10 + selection)
            check(
                any(prices[selection] == fee for prices in (r["before"], r["actual"]))
            )
            if not left or finish < left:
                same(fee, r["before"][selection])
            elif start >= right:
                same(fee, r["actual"][selection])
            quote = [item, fee]
        if i == 2:
            check(start >= logs[0]["time"] + pause - 1)
            if not left or finish < left:
                selection = best(r["before"])
            elif start >= right:
                selection = best(r["actual"])
            else:
                selection = logs[3]["quote"][0] - 10 if n > 3 else None
                check(selection in (best(r["before"]), best(r["actual"])))
            same(n == 3, selection is None)
        if i == 4 and mode == "guard":
            clear = info["clear"]
            check(type(clear) is bool)
            same(info, {"clear": clear})
            if "marked" not in r or start >= r["clear"] or finish < r["marked"]:
                same(clear, True)
            elif start >= r["marked"] and finish + 1 < r["save"][1]:
                same(clear, False)
        elif i:
            same(info, None)
        expected = {
            "route": "markup" if i == 0 and mode == "html" else route,
            "status": 201 if i == 3 else 200,
            "time": cursor,
            "opt": active,
            "panel": int(active),
            "echo": "ok" if active else "absent",
            "vary": active,
            "private": active,
            "rates": i == 4,
            "age": "0",
            "quote": quote,
        }
        for k in ("headers", "body", "request"):
            expected[k] = number(packet[k], 1, 524288)
        same(packet, expected)
    same(n == 2, pause == 1501)
    return pause, clear, selection


def grade(r, previous, end, *, facts=None, width=None, floor=None):
    if facts is None:
        facts = CASES[r["case"]]
        width = 600 if r["case"] == "urgent" else 1600
    left, right = inputs(r, previous, end, facts, width)
    pause, clear, pick = wire(r, left, right, facts)
    logs = r["traffic"]
    n = len(logs)
    origin, answer = r["origin"], r["answered"]
    gate = r["gates"][0]
    _, arrived, deadline, _, at = gate
    number(arrived, logs[1]["time"], origin)
    number(deadline, logs[1]["time"] + 15000, arrived + 15000)
    extra = 600 if r["mode"] == "pace" and r["case"] != "urgent" else 0
    if floor is not None:
        extra = floor
    number(at, origin + 100 + extra, min(answer, r["until"] - 1))
    same(gate, ["wait-ready", arrived, deadline, True, at])
    if n > 2:
        check(r["server"][2][0] >= at)
    state = {2: "not-ready", 3: "empty", 4: "above", 5: "checked"}[n]
    if n == 5:
        if clear is False or logs[3]["quote"] != logs[4]["quote"]:
            state = "rejected"
        elif right and r["server"][4][0] >= right and best(r["actual"]) != pick:
            state = "reranked"
    if n >= 4:
        same(logs[3]["quote"][1], 102200 if n == 4 else 100000)
    result = r["result"]
    same(result["state"], state)
    name = "ABC"[pick] if state == "checked" else None
    if state == "checked":
        check(n == 5 and clear is not False)
        (alert,) = result["alerts"]
        _, ask, by, _, sent = r["gates"][1]
        checked = number(alert["checked"], logs[4]["time"], ask)
        number(ask, checked, answer)
        number(by, logs[4]["time"] + 249, checked + 251)
        number(sent, ask, min(answer, by - 1))
        same(r["gates"][1], ["confirm-ready", ask, by, True, sent])
        expiry = min(end - 1000, checked + 30000)
        show = number(alert["show_by"], by - 2, min(by, checked + 250))
        same(
            result,
            old.DONE
            | {
                "state": state,
                "alerts": [
                    {
                        "number": 1,
                        "sku": "LEAD-" + name,
                        "total": 100000,
                        "checked": checked,
                        "show_by": show,
                        "hide_by": min(expiry - 150, checked + 9000),
                        "expires": expiry,
                    }
                ],
            },
        )
    else:
        same(result, old.DONE | {"state": state})
    same(len(r["gates"]), 1 + int(state == "checked"))
    attempt = r["attempt"]
    same(
        r["delivered"], state == "checked" and attempt < r["until"] and attempt <= show
    )
    if r["delivered"]:
        number(r["sent"], attempt, min(show, r["until"] - 1))
        number(r["closed"], r["dismissed"], r["dismissed"] + 100)
    final = best(r["actual"])
    goal = None if final is None else "ABC"[final]
    m = frames.frame_metrics(r, goal, name, left, right, end)
    # Conservative check on the last uninterrupted run after the seller was done.
    segment = None
    after = 0
    current = None
    labels = dict(r["frames"]["states"])
    for i, t in enumerate(r["frames"]["ticks"]):
        current = labels.get(i, current)
        stamp = r["start"] + t
        if stamp >= (right or 0) and current == goal and goal:
            if segment is None:
                segment = stamp
            after = max(after, stamp - segment)
        else:
            segment = None
    base = r["launch"]
    return m | {
        "goal": goal,
        "state": state,
        "opportunity": int(goal is not None),
        "strict": int(m["hit"] and after >= 3000),
        "http": n,
        "hint": pause,
        "clear": clear,
        "bytes": sum(t[k] for t in logs for k in ("body", "request", "headers")),
        "list": logs[0]["body"],
        "ready": origin + 100 - base,
        "until": r["until"] - base,
        "request": r["server"][2][0] - base if n > 2 else None,
        "final": logs[-1]["time"] - base if n == 5 else None,
        "save": [left - base, right - base] if left else None,
        "display": r.get("sent", base) - base if r["delivered"] else None,
    }


def clock(b, previous):
    check(set(b) == {"epoch", "edits", "rows"})
    epoch = number(b["epoch"], previous // 1000)
    start = number(b["edits"][0]["start"], epoch + 7, epoch + 9)
    same(len(b["edits"]), 3)
    end = (epoch + 241) * 1000
    previous = (epoch + 10) * 1000
    for k, x in enumerate(b["edits"]):
        proof = x["transition"]
        check(
            re.fullmatch(
                "[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                proof["id"],
            )
        )
        number(proof["regular_at"], start, epoch + 10)
        same(
            x,
            {
                "item": k + 10,
                "unit": 97500,
                "start": start,
                "end": end // 1000,
                "transition": {
                    "id": proof["id"],
                    "regular_at": proof["regular_at"],
                },
            },
        )
    check(len({x["transition"]["id"] for x in b["edits"]}) == 3)
    return previous, end


def _verify(raw, release):
    check(set(raw) == {"batches", "plan", "launcher", "runner", "calibration"})
    same(raw["calibration"], old.CALIBRATION)
    same(raw["plan"], signature(ROOT / "research/settle-plan.ko.md"))
    runner = (
        "results/measured/settle-release-runner.txt"
        if release
        else "results/measured/settle-runner.txt"
    )
    candidates = {signature(ROOT / runner)}
    if release:
        candidates.add(signature(ROOT / "optional/settle_live.py"))
    check(raw["runner"] in candidates)
    if release:
        from tools import settle_kit

        same(raw["launcher"], hashlib.sha256(settle_kit.package()).hexdigest())
    else:
        same(raw["launcher"], signature(SNAP))
    out = {}
    modes = MODES
    cases = list(CASES)
    same(len(raw["batches"]), 3)
    previous = 0
    for j, b in enumerate(raw["batches"]):
        previous, end = clock(b, previous)
        order = []
        for i in range(4 * j, 4 * j + 4):
            shift = i % len(modes)
            order.extend((cases[i], m) for m in modes[shift:] + modes[:shift])
        for (case, mode), r in zip(order, b["rows"], strict=True):
            same([r["case"], r["mode"]], [case, mode])
            out.setdefault(case, {})[mode] = grade(r, previous, end)
            previous = r["start"] + r["frames"]["ticks"][-1]
    return summary(modes, out)


def summary(modes, out):
    keys = (
        "opportunity",
        "hit",
        "strict",
        "miss",
        "wrong",
        "over",
        "unknown",
        "ticks",
        "uncertain",
        "http",
        "bytes",
        "list",
        "stale_span",
    )
    totals = {m: {k: sum(v[m][k] for v in out.values()) for k in keys} for m in modes}
    return {"cases": out, "total": totals}


def verify(raw, release=False):
    try:
        return _verify(raw, release)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("Invalid fee estimate experiment") from exc


SLACK = ROOT / "results/settle-slack.json"


def schedules():
    modes = ("plain", "slack", "combined")
    for j, width in enumerate((750, 1100, 1500)):
        for i, case in enumerate(("waive", "early", "lost")):
            shift = (j + i) % 3
            facts = (
                "100000" if i == 0 else "000100",
                width - (130 if i == 1 else 470),
                [width - 190, width - 290, 0][i],
            )
            for mode in modes[shift:] + modes[:shift]:
                yield str(width) + case, mode, width, facts


def slack(raw):
    from tools import settle_kit

    check(set(raw) == {"sources", "batches", "launcher", "calibration"})
    same(raw["launcher"], hashlib.sha256(settle_kit.package()).hexdigest())
    same(raw["calibration"], old.CALIBRATION)
    names = (
        "research/settle-slack-plan.ko.md",
        "optional/settle_slack.py",
        "optional/settle_live.py",
        "tools/settle_slack.py",
    )
    same(raw["sources"], {name: signature(ROOT / name) for name in names})
    (batch,) = raw["batches"]
    previous, end = clock(batch, 0)
    out = {}
    for (case, arm, width, facts), rawrow in zip(
        schedules(), batch["rows"], strict=True
    ):
        r = rawrow.copy()
        same(r.pop("policy"), arm)
        same([r["case"], r["mode"]], [case, "guard" if arm == "combined" else "plain"])
        floor = min(width - 450, 1000) if arm != "plain" else 0
        out.setdefault(case, {})[arm] = grade(
            r, previous, end, facts=facts, width=width, floor=floor
        )
        previous = r["start"] + r["frames"]["ticks"][-1]
    return summary(("plain", "slack", "combined"), out)


if __name__ == "__main__":
    for file in (FILE, RELEASE):
        print(
            json.dumps(verify(json.loads(file.read_bytes()), file == RELEASE)["total"])
        )
    print(json.dumps(slack(json.loads(SLACK.read_bytes()))["total"]))
