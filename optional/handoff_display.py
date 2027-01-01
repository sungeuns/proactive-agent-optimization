"""Rehearse synthetic out-of-stock events only on private Xvfb and Dunst instances."""

import argparse
import hashlib
import json
import time
from collections import Counter
from contextlib import ExitStack
from itertools import pairwise

from optional import native_display as native

REPORT = native.ROOT / "results/handoff-display.json"
ARMS = ("P", "C", "D", "R", "B")
GATES = ("paused", "busy")
# Release, unannounced stock loss, simulated signal receipt. Closing just
# before vs just after release distinguishes two orderings of the same tie.
CASES = {
    "stable": (320, None, None),
    "early": (320, 180, 240),
    "before": (320, 180, 320),
    "after": (320, 180, 320),
    "slow": (320, 180, 460),
    "silent": (320, 180, None),
    "handoff": (320, 405, 535),
    "visible": (320, 620, 680),
    "tight": (670, None, None),
}
STEPS = 3
END, HIDE, STOP = 1000, 890, 770
ASK, DISPATCH, CHECK, POLL = 40, 70, 45, 12
ms = native.ms


def require(x):
    if not x:
        raise ValueError("Inconsistent handoff trace")


def queue(s):
    r = s.properties.GetAll(native.COMMANDS, timeout=2)
    return [int(r["paused"]), int(r["displayedLength"]), int(r["waitingLength"])]


def blocker(s):
    import dbus

    return int(
        s.notify.Notify(
            "Agenda",
            dbus.UInt32(0),
            "",
            "Meeting",
            "Room 3",
            dbus.Array([], signature="s"),
            dbus.Dictionary({"transient": dbus.Boolean(True)}, signature="sv"),
            dbus.Int32(9000),
            timeout=2,
        )
    )


def calibrate(s):
    s.calibrate()
    msg = blocker(s)
    first = s.stable()
    require(first not in s.templates)
    s.templates[first] = "busy"
    price = s.send()
    second = s.stable()
    require(s.templates.get(second, "busy") == "busy" and queue(s) == [0, 1, 1])
    s.templates[second] = "busy"
    s.close(price)
    s.close(msg)
    require(s.templates.get(s.stable()) == "blank")


def observe(s, r, zero):
    start = ms()
    pixels = s.pixels()
    stop = ms()
    state = (
        s.templates.get(hashlib.sha256(pixels).hexdigest(), "unknown")
        if stop - start <= 4
        else "unknown"
    )
    if not r["frames"] or r["frames"][-1][1] != state:
        r["frames"].append([len(r["at"]), state])
    r["at"].append(stop - zero)


def close(s, r, zero, reason):
    if r["sent"] and not r["closed"]:
        start = ms() - zero
        s.close(r["sent"][2])
        r["closed"] = [reason, start, ms() - zero]


def trial(screens, gate, name, shift):
    release, loss, signal = CASES[name]
    rows = []
    for arm, s in zip(ARMS, screens, strict=True):
        require(queue(s) == [0, 0, 0] and s.state() == "blank")
        if gate == "paused":
            s.pause(True)
            key = None
        else:
            key = blocker(s)
        rows.append(
            {
                "arm": arm,
                "blocker": key,
                "at": [],
                "frames": [],
                "queue": [],
                "polls": 0,
                "ready": None,
                "quote": None,
                "sent": None,
                "closed": None,
                "resumed": None,
                "wake": None,
            }
        )
    zero = ms() + 50
    while ms() - zero < 1070:
        for s, r in zip(screens, rows, strict=True):
            observe(s, r, zero)
        for s, r in zip(screens, rows, strict=True):
            arm = r["arm"]

            def receive(s=s, r=r):
                r["wake"] = ms() - zero
                close(s, r, zero, "stock")

            if (
                arm in ("C", "B")
                and r["wake"] is None
                and signal is not None
                and name != "after"
                and ms() - zero >= signal
            ):
                receive()
            if r["resumed"] is None and ms() - zero >= release:
                if gate == "paused":
                    s.pause(False)
                else:
                    s.close(r["blocker"])
                r["resumed"] = ms() - zero
                if name == "after" and arm in ("C", "B"):
                    receive()
            t = ms() - zero
            if not r["sent"] and r["wake"] is None and ASK <= t < STOP:
                if arm in ("P", "C"):
                    origin = 0
                else:
                    if r["ready"] is None and t >= ASK + r["polls"] * POLL:
                        r["polls"] += 1
                        if queue(s) == [0, 0, 0]:
                            r["ready"] = ms() - zero
                    origin = r["ready"]
                    if arm in ("R", "B") and origin is not None:
                        if not r["quote"] and t >= origin + CHECK:
                            at = ms() - zero
                            r["quote"] = [at, loss is None or at < loss]
                        origin = r["quote"][0] if r["quote"] and r["quote"][1] else None
                at = ms() - zero
                if origin is not None and origin + DISPATCH <= at < STOP:
                    key = s.send(timeout=1600)
                    r["sent"] = [at, ms() - zero, key]
            if ms() - zero >= HIDE:
                close(s, r, zero, "cutoff")
            if len(r["queue"]) < 3 and ms() - zero >= (130, 280, 760)[len(r["queue"])]:
                r["queue"].append([ms() - zero, *queue(s)])
        time.sleep(0.003)
    for s, r in zip(screens, rows, strict=True):
        require(queue(s) == [0, 0, 0] and s.state() == "blank")
        r["score"] = score(r, loss)
    return {"gate": gate, "case": name, "shift": shift, "rows": rows}


def score(r, loss):
    times = r["at"]
    frames = r["frames"]
    require(times[0] < 0 and times[-1] >= END and frames[0][0] == 0)
    require(all(a <= b for a, b in pairwise(times)))
    require(all(i < j and a != b for (i, a), (j, b) in pairwise(frames)))
    cut = END if loss is None else loss
    exact = []
    unknown = 0
    span = 0
    for (i, state), j in zip(
        frames, [x[0] for x in frames[1:]] + [len(times)], strict=True
    ):
        require(
            0 <= i < j <= len(times) and state in ("blank", "exact", "busy", "unknown")
        )
        if state == "exact":
            exact.extend(times[i:j])
            during = [t for t in times[i:j] if t >= cut]
            if during:
                span += during[-1] - during[0]
        elif state == "unknown":
            unknown += j - i
    stale = [t for t in exact if t >= cut]
    return {
        "valid": any(0 <= t < cut for t in exact),
        "wrong": bool(stale),
        "first": min(exact, default=None),
        "last": max(exact, default=None),
        "stale_first": min(stale, default=None),
        "span": span,
        "after_end": any(t >= END for t in exact),
        "gap": max(b - a for a, b in pairwise(times)),
        "unknown": unknown,
    }


def measure():
    blocks = []
    with ExitStack() as stack:
        screens = [stack.enter_context(native.desktop()) for _ in ARMS]
        for s in screens:
            calibrate(s)
        tool, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        templates = [s.templates for s in screens]
        for shift in range(STEPS):
            for gate in GATES:
                for name in CASES:
                    block = trial(screens[shift:] + screens[:shift], gate, name, shift)
                    blocks.append(block)
                    print(
                        shift,
                        gate,
                        name,
                        [r["score"]["first"] for r in block["rows"]],
                        flush=True,
                    )
    return {
        "tool": str(tool),
        "version": str(version),
        "templates": templates,
        "blocks": blocks,
    }


def consistency(r, gate, name):
    release, loss, signal = CASES[name]
    arm = r["arm"]
    active = arm in ("C", "B") and signal is not None
    require((r["wake"] is not None) == active)
    if active:
        require(signal <= r["wake"] < HIDE)
        if name == "before":
            require(r["wake"] <= r["resumed"])
        if name == "after":
            require(r["wake"] >= r["resumed"])
    require(r["resumed"] >= release)
    require(bool(r["blocker"]) == (gate == "busy"))
    require(r["frames"][0][1] == ("busy" if gate == "busy" else "blank"))
    require(bool(r["polls"]) == (arm in ("D", "R", "B")))
    if arm in ("P", "C"):
        require(r["sent"] and r["ready"] is None and not r["quote"])
        origin = 0
    else:
        origin = r["ready"]
        if origin is None:
            require(active and r["wake"] <= r["resumed"] + 60 and not r["quote"])
        else:
            require(r["resumed"] <= origin < STOP)
        if r["quote"]:
            at, ok = r["quote"]
            require(arm in ("R", "B") and origin is not None)
            require(origin + CHECK <= at < STOP and ok is (loss is None or at < loss))
            if active:
                require(at <= r["wake"])
            origin = at if ok else None
        elif arm in ("R", "B") and origin is not None:
            require(active and r["wake"] <= origin + CHECK + 60)
            origin = None
    if r["sent"]:
        require(origin is not None and r["sent"][0] >= origin + DISPATCH)
        if active:
            require(r["sent"][1] <= r["wake"] and r["closed"][0] == "stock")
        if r["score"]["first"] is not None:
            require(r["score"]["first"] >= r["sent"][0])
    elif origin is not None:
        require(origin + DISPATCH + 60 >= STOP or active)
    for target, sample in zip((130, 280, 760), r["queue"], strict=True):
        at, paused, view, waiting = sample
        require(target <= at <= target + 60)
        if target < release:
            require([paused, view] == [int(gate == "paused"), int(gate == "busy")])
            require(
                waiting == int(arm in ("P", "C") and not (active and r["wake"] <= at))
            )
        else:
            require(paused == 0 and view in (0, 1) and waiting in (0, 1))


def summarize(report):
    """J is a post-hoc, zero-delay gate on the observed D submission, not a live lane."""
    out = {key: Counter() for key in (*ARMS, "J")}
    for block in report["blocks"]:
        loss = CASES[block["case"]][1]
        for r in block["rows"]:
            arm = r["arm"]
            for key in ("D", "J") if arm == "D" else (arm,):
                suppress = key == "J" and loss is not None and r["sent"][0] >= loss
                s = r["score"]
                out[key].update(
                    valid=int(s["valid"] and not suppress),
                    wrong=int(s["wrong"] and not suppress),
                    wrong_only=int(s["wrong"] and not s["valid"] and not suppress),
                    span=0 if suppress else s["span"],
                    skipped_valid=int(loss is None and not s["valid"]),
                    polls=r["polls"],
                    quotes=int(key == "J" or bool(r["quote"])),
                    sent=int(not suppress and bool(r["sent"])),
                )
    return out


def verify(report):
    require(report["tool"] == "dunst" and report["version"])
    for tpl in report["templates"]:
        require(set(tpl.values()) == {"blank", "wrong", "exact", "busy"})
    require(len(report["templates"]) == len(ARMS))
    cases = {(a, b, c) for a in GATES for b in CASES for c in range(STEPS)}
    for block in report["blocks"]:
        gate, name, shift = block["gate"], block["case"], block["shift"]
        require((gate, name, shift) in cases)
        cases.remove((gate, name, shift))
        loss = CASES[name][1]
        for arm, r in zip(ARMS, block["rows"], strict=True):
            require(r["arm"] == arm)
            require(r["score"] == score(r, loss))
            consistency(r, gate, name)
            if r["sent"]:
                t, done, key = r["sent"]
                reason, beg, ended = r["closed"]
                require(DISPATCH <= t < STOP and t <= done <= beg <= ended and key > 0)
                require(key != r["blocker"])
                require(
                    (reason == "cutoff" and beg >= HIDE)
                    or (
                        reason == "stock" and r["wake"] is not None and beg >= r["wake"]
                    )
                )
            else:
                require(not r["closed"] and r["score"]["first"] is None)
    require(not cases)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--save", action="store_true")
    save = cli.parse_args().save
    report = measure() if save else json.loads(REPORT.read_text())
    verify(report)
    if save:
        REPORT.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    print(json.dumps(summarize(report), indent=2))
    print("verified", len(report["blocks"]) * len(ARMS), "traces")


if __name__ == "__main__":
    main()
