"""Reconstruct the local fee-change experiment from the merchant, traffic and display traces."""

import hashlib
import json
import re
import zipfile
from itertools import pairwise
from pathlib import Path

from . import handoff_evidence as old

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/notice-live.json"
FAST = ROOT / "results/notice-fast.json"
WINDOW = ROOT / "results/notice-window.json"
SNAP = ROOT / "results/measured/notice-host.zip"
MODES = ("plain", "after", "timer", "notice")
CASES = {
    "steady": "000000",
    "urgent": "000000",
    "raise": "000100",
    "waive": "100000",
    "block": "000111",
    "open": "111000",
    "lower": "000001",
    "cancel": "000000",
    "visible": "000100",
    "lost-open": "000100",
    "lost-end": "000100",
    "reorder": "000100",
}
ADDED = {
    "slow": "000100",
    "silent": "000100",
    "undo": "000000",
    "middle": "000100",
    "edge": "000000",
    "orphan": "000000",
}
EXTRA = ("steady", "raise", "waive", "block", "open", "lower", "visible", "lost-open")
FIELDS = {
    "case",
    "mode",
    "events",
    "gates",
    "before",
    "start",
    "origin",
    "until",
    "result",
    "answered",
    "attempt",
    "delivered",
    "dismissed",
    "frames",
    "traffic",
    "restart",
    "actual",
}
same, number, best = old.same, old.number, old.best


def check(ok):
    if not ok:
        raise ValueError("Invalid notice trace")


def code(data, fast, window):
    handoff = "24b4c744afb0f56a3949d74a0692f833a5c4cfa9ec830379eeea7a20febc0ecc"
    same(data["handoff"], handoff)
    if not (fast or window):
        same(
            hashlib.sha256(SNAP.read_bytes()).hexdigest(),
            "9ce238fa511e9f5e5cdd35a9392924ee697b0fa71d33887672c926bb3c925dd7",
        )
    names = ("tools.notice", "tools.notice_owner")
    if window:
        names += ("tools.notice_window",)
    hashes = {}
    for name in names:
        path = name.replace(".", "/") + ".py"
        if fast or window:
            buf = (ROOT / path).read_bytes()
        else:
            with zipfile.ZipFile(SNAP) as z:
                buf = z.read(path)
        hashes[name] = hashlib.sha256(buf).hexdigest()
    same(data["host"], hashes)
    same(data["calibration"], old.CALIBRATION)


def messages(r, fast):
    case, mode, t = r["case"], r["mode"], r["origin"]
    nums = [100000 + int(k) * 2200 for k in (CASES | ADDED)[case]]
    same(r["before"], nums[:3])
    same(r["actual"], nums[3:])
    if case in ("steady", "urgent", "edge"):
        same(r["events"], [])
        return None, None, []
    lead = t + (1400 if case in ("visible", "undo") else 0)
    first, second = r["events"]
    indices = [10 + i for i in range(3) if nums[i] != nums[i + 3]] or [10]
    left, right = r["save"]
    number(left, lead + (760 if case in ("slow", "silent") else 240), r["dismissed"])
    number(right, left, r["dismissed"])
    delivered = []
    for i, (msg, phase) in enumerate(
        zip(
            (first, second),
            (
                "opening",
                "unchanged" if case in ("cancel", "undo", "orphan") else "saved",
            ),
            strict=True,
        )
    ):
        when = number(msg["sent"], right if i else lead, r["dismissed"] if i else left)
        body = {
            "format": "offerwatch-fee-edit-1",
            "edit": "a" * 32,
            "items": indices,
            "phase": phase,
        }
        size = len(json.dumps(body, separators=(",", ":")).encode())
        lost = (
            mode == "plain"
            or (i == 0 and (mode not in ("notice", "room") or case == "lost-open"))
            or (i == 1 and case in ("lost-end", "orphan"))
            or case == "silent"
        )
        delay = (0 if fast else 100) if i else (850 if case == "reorder" else 0)
        received = (
            None if lost else number(msg["received"], when + delay, r["dismissed"])
        )
        same(
            msg,
            {
                "phase": phase,
                "items": indices,
                "sent": when,
                "size": size,
                "received": received,
            },
        )
        if not lost:
            delivered.append((received, phase, indices, size))
    return left, right, sorted(delivered)


def frame_metrics(r, goal, pick, left, right, end):
    f = r["frames"]
    same(sorted(f), ["states", "ticks"])
    ticks = f["ticks"]
    number(ticks[0], 0, 90)
    check(len(ticks) > 10)
    gap = max(number(number(b) - number(a), 1, 100) for a, b in pairwise(ticks))
    number(ticks[-1] + r["start"], r["dismissed"] + 140, end - 7000)
    changes = f["states"]
    same(changes[0], [0, "blank"])
    same(changes[-1][1], "blank")
    labels = dict(changes)
    check(len(labels) == len(changes))
    prev = -1
    current = None
    for pos, name in changes:
        prev = number(pos, prev + 1, len(ticks) - 1)
        check(name in ("blank", "unknown", "A", "B", "C") and name != current)
        current = name
    visible = []
    segments = []
    last = None
    stale = []
    before = []
    unmatched = uncertain = 0
    for i, tick in enumerate(ticks):
        if i in labels:
            current = labels[i]
        if current in ("blank", "unknown"):
            unmatched += int(current == "unknown")
            last = None
            continue
        at = tick + r["start"]
        check(
            r["delivered"] and current == pick and r["sent"] <= at <= r["closed"] + 100
        )
        visible.append(at)
        if last is not None:
            segments[-1][1] = at
        else:
            segments.append([at, at])
        last = at
        if left is not None and left <= at < right:
            uncertain += 1
        if right is not None and at >= right and pick != goal:
            stale.append(at)
        if left is not None and at < left and pick != "ABC"[best(r["before"])]:
            before.append(at)
    first = visible[0] if visible else None
    sustained = max((b - a for a, b in segments), default=0)
    eligible = (
        first is not None
        and first < r["until"]
        and first <= r["result"]["alerts"][0]["show_by"]
    )
    correct = eligible and pick == goal and sustained >= 3000 and not before
    span = (
        sum(max(0, b - max(a, right)) for a, b in segments)
        if right and pick != goal
        else 0
    )
    return {
        "seen": pick if visible else None,
        "hit": int(correct),
        "miss": int(goal is not None and not correct),
        "wrong": int(bool(stale or before)),
        "over": int(bool(stale) and r["actual"]["ABC".index(pick)] > 100000),
        "gap": gap,
        "unknown": unmatched,
        "ticks": len(ticks),
        "uncertain": uncertain,
        "stale_span": stale[-1] - stale[0] if stale else 0,
        "post_ms": span,
        "first": first - r["origin"] - 100 if first is not None else None,
        "held": sustained,
    }


def grade(r, fast, previous, end):
    check(
        set(r)
        == FIELDS
        | ({"save"} if r["events"] else set())
        | ({"sent", "closed"} if r["delivered"] else set())
    )
    same(r["restart"], old.DONE)
    start = number(r["start"], previous, end - 7000)
    origin = number(r["origin"], start + 60, end - 7000)
    until = origin + {"urgent": 700, "middle": 1050, "edge": 1300}.get(r["case"], 1700)
    same(r["until"], until)
    answer = number(r["answered"], origin, end - 7000)
    attempt = number(r["attempt"], answer + (0 if fast else 150), end - 7000)
    dismissed = number(r["dismissed"], attempt + 100, end - 7000)
    left, right, messages_seen = messages(r, fast)
    traffic = r["traffic"]
    check(all(x["time"] < y["time"] for x, y in pairwise(traffic)))
    gate = r["gates"][0]
    _, arrived, deadline, admit, at = gate
    check(len(traffic) in (2, 3, 5) and len(r["gates"]) in (1, 2))
    number(arrived, traffic[1]["time"], origin)
    number(deadline, traffic[1]["time"] + 15000, arrived + 15000)
    number(at, origin + 100 + (600 if r["mode"] == "timer" else 0), answer)
    same(gate, ["wait-ready", arrived, deadline, len(traffic) > 2, at])
    if not admit:
        check(at >= until)
    else:
        check(at < until and at <= traffic[2]["time"])
    if (
        len(messages_seen)
        and messages_seen[0][1] == "opening"
        and messages_seen[0][0] < at
    ):
        check(not admit or (len(messages_seen) > 1 and messages_seen[1][0] <= at))
    if r["mode"] in ("pace", "room") and until >= origin + 1300:
        check(
            at >= origin + 700
            or any(t <= at and stage != "opening" for t, stage, _, _ in messages_seen)
        )
    base = r["actual"] if right and right <= at else r["before"]
    selection = best(base)
    name = "ABC"[selection] if selection is not None else None
    check(len(traffic) == (2 if not admit else 3 if selection is None else 5))
    # Readbacks during the PHP call are not time-stamped SQL commits. The two
    # quotes must agree with the last completed edit at the address gate.
    old.wire(
        dict(r, began=start, before=base, actual=base, edit=[answer, None, answer]),
        len(traffic),
        selection,
    )
    result = r["result"]
    state = result["state"]
    expected = "not-ready" if not admit else "empty" if selection is None else "checked"
    same(state, expected)
    same(len(r["gates"]), 1 + int(state == "checked"))
    if state == "checked":
        (alert,) = result["alerts"]
        _, ask, by, _, sent = r["gates"][1]
        checked = number(alert["checked"], traffic[-1]["time"], ask)
        number(ask, checked, answer)
        number(by, traffic[-1]["time"] + 249, checked + 251)
        number(sent, ask, min(answer, by - 1))
        same(r["gates"][1], ["confirm-ready", ask, by, True, sent])
        expiry = min(end - 1000, checked + 30000)
        show_by = number(alert["show_by"], by - 2, min(by, checked + 250))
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
                        "show_by": show_by,
                        "hide_by": min(expiry - 150, checked + 9000),
                        "expires": expiry,
                    }
                ],
            },
        )
    else:
        same(result, old.DONE | {"state": state})
    conflicts = [
        t
        for t, phase, items, _ in messages_seen
        if t > at
        and not (
            phase == "opening"
            and any(p != "opening" and other <= t for other, p, _, _ in messages_seen)
        )
        and phase != "unchanged"
        and selection is not None
        and min(items) <= selection + 10
    ]
    allowed = (
        state == "checked"
        and attempt < until
        and attempt <= show_by
        and not any(t < attempt for t in conflicts)
    )
    if attempt not in conflicts:
        same(r["delivered"], allowed)
    else:
        check(type(r["delivered"]) is bool)
    if r["delivered"]:
        sent = number(r["sent"], attempt, min(until - 1, show_by))
        until_close = min([dismissed] + [t for t in conflicts if t >= attempt])
        number(r["closed"], max(sent, until_close), until_close + 100)
    final = best(r["actual"])
    goal = "ABC"[final] if final is not None else None
    metrics = frame_metrics(r, goal, name, left, right, end)
    return metrics | {
        "goal": goal,
        "chosen": name if state == "checked" else None,
        "state": state,
        "opportunity": int(goal is not None),
        "http": len(traffic),
        "packets": len(messages_seen),
        "bytes": sum(e[3] for e in messages_seen),
        "admitted": admit,
        "window": until - origin - 100,
        "request": at - origin - 100 if admit else None,
        "changed": right - origin - 100 if right else None,
        "submitted": attempt - origin - 100 if r["delivered"] else None,
        "received": [[t - origin - 100, phase] for t, phase, _, _ in messages_seen],
    }


def _verify(raw, fast, window):
    check(set(raw) == {"host", "batches", "calibration", "handoff"})
    check(not (window and fast))
    code(raw, fast, window)
    out = {}
    modes = ("after", "notice") if fast else MODES
    cases = EXTRA if fast else tuple(CASES)
    if window:
        modes = ("pace", "room")
        cases = tuple(CASES | ADDED)
    same(len(raw["batches"]), 3 if window else 1 if fast else 2)
    previous = 0
    for j, b in enumerate(raw["batches"]):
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
        order = []
        for i in range(len(cases)) if fast else range(6 * j, 6 * j + 6):
            shift = i % len(modes)
            order.extend((cases[i], m) for m in modes[shift:] + modes[:shift])
        for (case, mode), r in zip(order, b["rows"], strict=True):
            same([r["case"], r["mode"]], [case, mode])
            out.setdefault(case, {})[mode] = grade(r, fast, previous, end)
            previous = r["start"] + r["frames"]["ticks"][-1]
    keys = (
        "opportunity",
        "hit",
        "miss",
        "wrong",
        "over",
        "ticks",
        "unknown",
        "uncertain",
        "stale_span",
        "http",
        "bytes",
        "packets",
    )
    totals = {m: {k: sum(v[m][k] for v in out.values()) for k in keys} for m in modes}
    return {"cases": out, "total": totals}


def verify(raw, fast=False, window=False):
    try:
        return _verify(raw, fast, window)
    except (KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("Invalid notice experiment") from exc


if __name__ == "__main__":
    for path in (FILE, FAST, WINDOW):
        print(
            json.dumps(
                verify(json.loads(path.read_bytes()), path == FAST, path == WINDOW)[
                    "total"
                ],
                indent=2,
            )
        )
