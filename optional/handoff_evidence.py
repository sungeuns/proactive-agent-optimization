"""Offline-only audit of one handoff trace. Keep ground truth separate from CLI output."""

import argparse
import hashlib
import json
import re
from collections import Counter
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/handoff-live.json"
RELEASE = ROOT / "results/handoff-release.json"
PAIR = ("list", "address")
ARCHIVE = ROOT / "results/measured/handoff-control.zip"
LAUNCHER = "f62575079829f290416ac5fb79c573163b45f457c49a5332c719020ccb032abe"
# Reuse the independently calibrated identical Select notification templates.
CALIBRATION = {
    "blank": "66e3bd7aa2a796d2f38a8241ced173341badb4ace80eb63ce2689bf59b6bf468",
    "A": "fcfd76a3a2f9fe5bebc04a613f3b38d4619fbba2517e99032130817de8468275",
    "B": "4d1c3b618410cca9e400240fc7e2258c233a81dd63fb3567651fbd1ac41d8c69",
    "C": "f1a9e2429700501ecbef01248060ac9c203e916fc5ff3ee81edd50d5ed6ba6c0",
    "wrong": "e6769e31fbf08fb3ee9b255bff902ca2131455435b38375fb949dd83cbda85cc",
}
ROUTES = ("list", "cart", "address", "add", "confirm")
ARMS = ("early", "start", "address", "final")
PAUSE = {"start": 0, "list": 1, "address": 2, "final": 4}
TERMS = {
    "steady": ("000", "000"),
    "waive": ("100", "000"),
    "raise": ("000", "100"),
    "block": ("000", "111"),
    "open": ("111", "000"),
    "after": ("000", "100"),
    "leave": ("000", "000"),
    "refuse": ("000", "000"),
}
DONE = {"state": "done", "next": None, "alerts": [], "hide": []}
FIELDS = {
    "initial",
    "before",
    "gates",
    "began",
    "answered",
    "edit",
    "ready",
    "traffic",
    "restart",
    "start",
    "finished",
    "result",
    "shown",
    "dismissed",
    "frames",
    "actual",
}


def require(ok):
    if not ok:
        raise ValueError("Invalid handoff measurement")


def same(got, want):
    require(json.dumps(got, sort_keys=True) == json.dumps(want, sort_keys=True))


def number(x, lo=0, hi=10**15):
    require(type(x) is int and lo <= x <= hi)
    return x


def edits(data):
    epoch = number(data["epoch"], 1)
    ids = set()
    require(len(data["edits"]) == 3)
    sale = number(data["edits"][0]["start"], epoch + 8, epoch + 10)
    for item, row in enumerate(data["edits"], 10):
        transition = row["transition"]
        key = transition["id"]
        require(
            re.fullmatch("[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", key)
            and key not in ids
        )
        ids.add(key)
        stamp = number(transition["regular_at"], sale, epoch + 11)
        same(
            row,
            {
                "item": item,
                "unit": 97500,
                "start": sale,
                "end": epoch + 242,
                "transition": {"id": key, "regular_at": stamp},
            },
        )
    return (epoch + 11) * 1000, (epoch + 242) * 1000


def frames(row, pick, end):
    start = row["start"]
    f = row["frames"]
    require(set(f) == {"states", "ticks"})
    ticks = f["ticks"]
    require(len(ticks) > 20)
    number(ticks[0], 0, 80)
    gaps = [number(number(b) - number(a), 1, 100) for a, b in pairwise(ticks)]
    number(start + ticks[-1], row["dismissed"] + 360, end - 1000)
    if pick is None:
        same(f["states"], [[0, "blank"]])
        return max(gaps), None
    (_, _), (first, _), (clear, _) = f["states"]
    number(first, 1, len(ticks) - 3)
    number(clear, first + 1, len(ticks) - 2)
    same(f["states"], [[0, "blank"], [first, "ABC"[pick]], [clear, "blank"]])
    on = start + ticks[first]
    last = start + ticks[clear - 1]
    alert = row["result"]["alerts"][0]
    number(on, row["finished"], end - 7000)
    number(last, max(on + 3000, row["dismissed"] - 100), alert["hide_by"])
    number(start + ticks[clear], last + 1, row["dismissed"] + 1000)
    return max(gaps), on


def wire(row, n, pick):
    traffic = row["traffic"]
    require(len(traffic) == n)
    at = row["began"]
    for route, t in zip(ROUTES[:n], traffic, strict=True):
        at = number(t["time"], at, row["answered"])
        active = route in ("address", "confirm")
        values = None
        if route in ("add", "confirm"):
            values = [10 + pick, amounts(row, at)[pick]]
        expected = {
            "route": route,
            "status": 201 if route == "add" else 200,
            "opt": active,
            "panel": int(active),
            "echo": "ok" if active else "absent",
            "rates": route == "confirm",
            "vary": active,
            "private": active,
            "age": "0",
            "time": at,
            "quote": values,
        }
        for field in ("headers", "request", "body"):
            expected[field] = number(t[field], 1, 524288)
        same(t, expected)


def amounts(row, at):
    left, _, right = row["edit"]
    require(at <= left or at >= right)
    return row["before"] if at <= left else row["actual"]


def best(prices):
    return next((i for i, p in enumerate(prices) if p <= 100000), None)


def grade(case, arm, row, previous, end, *, release=False):
    """Validate one measured lane using the last frame and deadline in Unix ms."""
    require(arm in PAUSE or arm == "early")
    require(set(row) == FIELDS)
    prior, after = ([2200 * int(x) for x in bits] for bits in TERMS[case])
    same(row["initial"], prior)
    same(row["before"], [100000 + x for x in prior])
    same(row["actual"], [100000 + x for x in after])
    same(row["restart"], DONE)
    start = number(row["start"], previous, end - 7000)
    began = number(row["began"], start + 130, end - 7000)
    answered = number(row["answered"], began, end - 7000)
    ready = number(row["ready"], began + 2000, end - 7000)
    finished = number(row["finished"], max(ready, answered), end - 7000)
    left, fees, right = row["edit"]
    same(fees, after)
    late = case == "after"
    number(left, max(ready, answered) if late else began + 1200, finished)
    number(right, left, finished if late else ready)
    # Position of the first eligibility decision follows the actual address response.
    traffic = row["traffic"]
    pick = None if case == "leave" else best(amounts(row, traffic[2]["time"]))
    n = PAUSE[arm] if case == "leave" else 3 if pick is None else 5
    wire(row, n, pick)
    state = "checked"
    if case in ("leave", "refuse"):
        state = "not-ready"
    elif pick is None:
        state = "empty"
    else:
        final = amounts(row, traffic[4]["time"])
        if final[pick] != traffic[3]["quote"][1]:
            state = "rejected"
        elif best(final) != pick:
            state = "reranked"
    waiting = arm != "early" and (n > PAUSE[arm] or case == "leave")
    confirm = arm != "early" and (state == "checked" or case == "refuse")
    gates = row["gates"]
    require(len(gates) == int(waiting) + int(confirm))
    if waiting:
        index = PAUSE[arm]
        begin = traffic[index - 1]["time"] if index else began
        _, at, before, _, sent = gates[0]
        number(at, begin, ready)
        number(before, begin + 15000, at + 15000)
        number(sent, ready, min(before - 1, answered))
        same(gates[0], ["wait-ready", at, before, case != "leave", sent])
        if not late:
            require(at <= left)
        if n > index:
            require(sent <= traffic[index]["time"])
    else:
        require(answered <= ready and answered <= left)
    if confirm:
        _, at, before, _, sent = gates[-1]
        last = traffic[-1]["time"]
        number(at, last, answered)
        # The relay logs its wall time before the client receives the body.
        # The release also projects the monotonic deadline onto integer wall
        # milliseconds. Allow one tick of rounding, only for that projection.
        number(before, last + 251 - int(release), at + 251)
        number(sent, at, min(before - 1, answered))
        same(gates[-1], ["confirm-ready", at, before, case != "refuse", sent])
    expected = DONE | {"state": state}
    show = False
    by = end - 7000
    if state == "checked":
        (event,) = row["result"]["alerts"]
        checked = number(event["checked"], traffic[-1]["time"], answered)
        expires = min(checked + 30000, end - 1000)
        if confirm:
            by = before - 1
            require(by <= checked + 250 and checked <= at)
            if release:
                by = number(
                    event["show_by"],
                    max(sent, last + 249, by - 1),
                    min(checked + 250, end - 7000, by + 1),
                )
        expected["alerts"] = [
            {
                "sku": "LEAD-" + "ABC"[pick],
                "number": 1,
                "total": 100000,
                "checked": checked,
                "show_by": by,
                "expires": expires,
                "hide_by": min(checked + 9000, expires - 150),
            }
        ]
        show = finished <= by
    same(row["result"], expected)
    same(row["shown"], show)
    dismissed = number(row["dismissed"], finished + (3600 if show else 640), end - 1000)
    gap, on = frames(row, pick if show else None, end)
    goal = None if case in ("leave", "refuse") else best(row["actual"])
    correct = show and pick == goal and on <= by
    return {
        "goal": "ABC"[goal] if goal is not None else None,
        "seen": "ABC"[pick] if show else None,
        "state": state,
        "hit": int(correct),
        "wrong": int(show and pick != goal),
        "late": int(show and on > by),
        "missed": int(goal is not None and not correct),
        "over": int(show and row["actual"][pick] > 100000),
        "last_gap": gap,
        "http": n,
        "before_ready": sum(t["time"] < ready for t in traffic),
        "first_ms": on - ready if show else None,
        "edit_ms": left - began,
        "end": max(dismissed, start + row["frames"]["ticks"][-1]),
    }


def verify_one(case, arm, row, previous, end, *, release=False):
    try:
        return grade(case, arm, row, previous, end, release=release)
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Invalid handoff lane") from exc


def _verify(data, *, release=False):
    require(set(data) == {"epoch", "edits", "launcher", "calibration", "cases"})
    if release:
        from tools import handoff_kit

        same(data["launcher"], hashlib.sha256(handoff_kit.package()).hexdigest())
    else:
        same(hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(), LAUNCHER)
        same(data["launcher"], LAUNCHER)
    same(data["calibration"], CALIBRATION)
    previous, end = edits(data)
    cases = data["cases"]
    require(set(cases) == set(TERMS))
    out = {}
    summary = {arm: Counter() for arm in (PAIR if release else ARMS)}
    for i, case in enumerate(TERMS):
        if release:
            order = PAIR if i % 2 == 0 else PAIR[::-1]
        else:
            order = ARMS[i % 4 :] + ARMS[: i % 4] if i < 6 else ("address",)
        require(set(cases[case]) == set(order))
        out[case] = {}
        for arm in order:
            result = verify_one(
                case, arm, cases[case][arm], previous, end, release=release
            )
            previous = result.pop("end")
            out[case][arm] = result
            if i < 5:
                summary[arm].update(
                    {
                        k: result[k]
                        for k in ("hit", "wrong", "missed", "late", "over", "http")
                    }
                )
    return {"main": summary, "cases": out}


def verify(data):
    try:
        return _verify(data)
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Invalid handoff report") from exc


def verify_release(data):
    try:
        return _verify(data, release=True)
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError("Invalid release trace") from exc


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--release", action="store_true")
    check, path = (
        (verify_release, RELEASE) if cli.parse_args().release else (verify, REPORT)
    )
    print(json.dumps(check(json.loads(path.read_text())), indent=2))
