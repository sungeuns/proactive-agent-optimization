"""Can checking readiness and withdrawing a queued notification protect a deadline?"""

import argparse
import hashlib
import json
import time
from contextlib import ExitStack
from itertools import pairwise

from optional.native_display import COMMANDS, ROOT, desktop, ms, must
from pilot.display import grade

REPORT = ROOT / "results/receipt-deadline.json"
END = 900
GUARD = 140
RESERVE = 50
RELEASE = {"early": 330, "through": 1080, "race": 1080}
POLICIES = ("timeout", "deadline", "guard", "ready", "ready_guard", "lost")
READINESS = ("ready", "ready_guard", "lost")
CLOSE = {
    "deadline": END,
    "guard": END - GUARD,
    "ready_guard": END - GUARD,
    "lost": END - GUARD,
}
ROUNDS = 3
GAP = 80


def delay(policy, paused, at):
    if at < 0 or at >= END - GUARD or (policy in READINESS and paused):
        return None
    return END - RESERVE - at


def queue(screen):
    data = screen.properties.GetAll(COMMANDS, timeout=2)
    return [int(data["displayedLength"]), int(data["waitingLength"])]


def score(samples):
    evidence = grade(samples=samples, start=0, end=END, max_gap=GAP)
    seen = [t for t, status in samples if status == "exact"]
    return {
        "covered": evidence["coverage"],
        "first": min(seen, default=None),
        "last": max(seen, default=None),
        "max_gap": max(b[0] - a[0] for a, b in pairwise(samples)),
        "on_time": any(0 <= t < END for t in seen),
        "past_end": any(t >= END for t in seen),
    }


def trial(screens, case, rotation):
    rows = []
    ids = {}
    for policy, screen in zip(POLICIES, screens, strict=True):
        must(screen.state() == "blank" and queue(screen) == [0, 0], "dirty desktop")
        if case != "race":
            screen.pause(True)
        rows.append(
            {
                "policy": policy,
                "checks": [],
                "samples": [],
                "sent": None,
                "paused": None,
                "close": None,
            }
        )
    zero = ms() + 100
    resumed = None
    while ms() - zero < 2060:
        for row, screen in zip(rows, screens, strict=True):
            start = ms()
            pixels = screen.pixels()
            stop = ms()
            state = screen.templates.get(hashlib.sha256(pixels).hexdigest(), "unknown")
            row["samples"].append(
                [stop - zero, state if stop - start <= 4 else "unknown"]
            )
        if resumed is None and ms() - zero >= RELEASE[case]:
            for row, screen in zip(rows, screens, strict=True):
                screen.pause(False)
                row["resume"] = ms() - zero
            resumed = ms() - zero
        for row, screen in zip(rows, screens, strict=True):
            at = ms() - zero
            p = row["policy"]
            if row["sent"] is None and 65 <= at < END - GUARD:
                paused = False
                if p in READINESS:
                    paused = bool(screen.properties.Get(COMMANDS, "paused", timeout=2))
                    row["checks"].append([ms() - zero, paused])
                if case == "race" and not paused:
                    # Force the state change strictly after the check but before Notify.
                    screen.pause(True)
                    row["paused"] = ms() - zero
                submitted = ms() - zero
                ttl = delay(p, paused, submitted)
                if ttl is not None:
                    if p == "lost":
                        screen.send(
                            timeout=ttl
                        )  # Deliberately discard the returned ID.
                    else:
                        ids[p] = screen.send(timeout=ttl)
                    row["sent"] = [submitted, ttl, ms() - zero]
            if (
                p in CLOSE
                and p in ids
                and row["close"] is None
                and ms() - zero >= CLOSE[p]
            ):
                begin = ms() - zero
                screen.close(ids[p])
                row["close"] = [begin, ms() - zero]
            for target, key in ((570, "before"), (990, "after")):
                if key not in row and ms() - zero >= target:
                    row[key] = [ms() - zero, *queue(screen)]
        time.sleep(0.010)
    for row, screen in zip(rows, screens, strict=True):
        must(screen.state() == "blank" and queue(screen) == [0, 0], "uncleared desktop")
        row["score"] = score(row["samples"])
    return {"case": case, "rotation": rotation, "rows": rows}


def measure():
    blocks = []
    with ExitStack() as stack:
        screens = [stack.enter_context(desktop()) for _ in POLICIES]
        for screen in screens:
            screen.calibrate()
        name, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        for shift in range(ROUNDS):
            for case in RELEASE:
                block = trial(screens[shift:] + screens[:shift], case, shift)
                print(case, [r["score"]["last"] for r in block["rows"]], flush=True)
                blocks.append(block)
    return {
        "name": str(name),
        "version": str(version),
        "end": END,
        "guard": GUARD,
        "reserve": RESERVE,
        "blocks": blocks,
    }


def verify(report):
    if (
        report["name"] != "dunst"
        or not report["version"]
        or (report["end"], report["guard"], report["reserve"]) != (END, GUARD, RESERVE)
    ):
        raise ValueError("Unexpected setup")
    if [b["case"] for b in report["blocks"]] != list(RELEASE) * ROUNDS:
        raise ValueError("Missing scenario")
    for i, block in enumerate(report["blocks"]):
        case = block["case"]
        if block["rotation"] != i // len(RELEASE) or [
            r["policy"] for r in block["rows"]
        ] != list(POLICIES):
            raise ValueError("Wrong conditions")
        for row in block["rows"]:
            p = row["policy"]
            sent = row["sent"]
            checks = row["checks"]
            close = row["close"]
            if bool(checks) != (p in READINESS) or row["resume"] < RELEASE[case]:
                raise ValueError("Unexpected renderer state")
            if case != "race" and any(
                paused != (at < row["resume"]) for at, paused in checks
            ):
                raise ValueError("State query does not match pause interval")
            for key, target in (("before", 570), ("after", 990)):
                observed, displayed, waiting = row[key]
                if observed < target or (displayed, waiting) not in (
                    (0, 0),
                    (1, 0),
                    (0, 1),
                ):
                    raise ValueError("Inconsistent private queue")
            if not row["before"][0] < END < row["after"][0] or (
                case != "early" and row["after"][0] >= row["resume"]
            ):
                raise ValueError("Queue observation outside planned period")
            if sent:
                at, ttl, returned = sent
                if not 65 <= at <= returned < END - GUARD or ttl != delay(p, False, at):
                    raise ValueError("Invalid timeout")
                if checks and (checks[-1][1] or checks[-1][0] > at):
                    raise ValueError("No readiness observation")
                if (
                    case == "race"
                    and not (checks[-1][0] if checks else 0) <= row["paused"] <= at
                ):
                    raise ValueError("Missing race")
            elif (
                case != "through"
                or not checks
                or not all(paused for _, paused in checks)
            ):
                raise ValueError("Unexpected suppression")
            if bool(close) != (p in CLOSE and p != "lost" and bool(sent)) or (
                close and not CLOSE[p] <= close[0] <= close[1]
            ):
                raise ValueError("Unexpected withdrawal")
            if row["score"] != score(row["samples"]) or any(
                s == "wrong" for _, s in row["samples"]
            ):
                raise ValueError("Unexpected framebuffer score")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = measure() if args.save else json.loads(REPORT.read_bytes())
    verify(report)
    if args.save:
        REPORT.write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n"
        )
    rows = [row for block in report["blocks"] for row in block["rows"]]
    print(
        len(rows),
        "cases,",
        sum(r["score"]["covered"] for r in rows),
        "covered, maximum sample gap",
        max(r["score"]["max_gap"] for r in rows),
        "ms",
    )


if __name__ == "__main__":
    main()
