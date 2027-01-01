"""Preannounced price changes on isolated synthetic Dunst displays. Offline by default."""

import argparse
import hashlib
import json
import time
from contextlib import ExitStack
from itertools import pairwise
from pathlib import Path

from optional import native_display as n

OUT = Path(__file__).resolve().parents[1] / "results/notice-screen.json"
ARMS = ("now", "g5", "g15", "g40", "post", "post60")
# Clock events in ms. Observations and recorded calls use relative microseconds.
END = 540
DUE = 300
LEADS = (3, 8, 15, 30, 80, 180)
# (real switch, sequence of (delivery, new deadline or withdrawal))
CASES = {
    **{f"lead{x}": (DUE, ((DUE - x, DUE),)) for x in LEADS},
    "none": (DUE, ()),
    "idle": (None, ()),
    "cancel": (None, ((120, DUE), (190, None))),
    "cancel8": (None, ((120, DUE), (292, None))),
    "extend": (420, ((120, DUE), (190, 420))),
    "advance": (235, ((120, DUE), (195, 235))),
    "missed": (420, ((120, DUE),)),
    "stall": (DUE, ((120, DUE),)),
}


def require(ok):
    if not ok:
        raise ValueError("Invalid price notice experiment")


def due(name, arm, at):
    change, warnings = CASES[name]
    if name == "stall" and 288000 <= at < 317000:
        return None
    if at >= END * 1000:
        return "ordinary"
    if change is not None and at >= (change + 60 * (arm == "post60")) * 1000:
        return "actual"
    if arm in ("post", "post60"):
        return None
    for received, target in reversed(warnings):
        if received * 1000 <= at:
            if target is not None and (
                arm == "now" or at >= (target - int(arm[1:])) * 1000
            ):
                return "notice"
            break
    return None


def us():
    return time.monotonic_ns() // 1000


def observe(screen, row, zero):
    left = us()
    raw = screen.pixels()
    right = us()
    state = screen.templates.get(hashlib.sha256(raw).hexdigest(), "unknown")
    if not row["states"] or state != row["states"][-1][1]:
        row["states"].append([len(row["frames"]), state])
    row["frames"].append([left - zero, right - left])


def run(screens, name, rotation):
    # No incoming messages, queue or user display. Begin only after all
    # six isolated desktops show the calibrated, correct price.
    rows = []
    for i, s in enumerate(screens):
        require(s.state() == "blank")
        rows.append(
            {
                "arm": ARMS[(i + rotation) % len(ARMS)],
                "id": s.send(timeout=5000),
                "closed": None,
                "last_poll": None,
                "states": [],
                "frames": [],
            }
        )
    until = us() + 1500000
    while not all(s.state() == "exact" for s in screens):
        require(us() < until)
        time.sleep(0.004)
    zero = us() + 12000
    while us() - zero < 615000:
        for screen, row in zip(screens, rows, strict=True):
            observe(screen, row, zero)
        for screen, row in zip(screens, rows, strict=True):
            if row["closed"]:
                continue
            at = us() - zero
            why = due(name, row["arm"], at)
            if why is None:
                row["last_poll"] = at
                continue
            start = us() - zero
            screen.close(row["id"])
            row["closed"] = [at, start, us() - zero, why]
        time.sleep(0.0006)
    for s in screens:
        require(s.state() == "blank")
    return {"case": name, "rotation": rotation, "rows": rows}


def measure():
    blocks = []
    with ExitStack() as stack:
        screens = [stack.enter_context(n.desktop()) for _ in ARMS]
        for s in screens:
            s.calibrate()
        tool, _, version, _ = screens[0].notify.GetServerInformation(timeout=2)
        names = list(CASES)
        for rotation in range(len(ARMS)):
            pos = 3 * rotation % len(names)
            for name in names[pos:] + names[:pos]:
                blocks.append(run(screens, name, rotation))
                print(len(blocks), name, flush=True)
        return {
            "daemon": str(tool),
            "version": str(version),
            "templates": [s.templates for s in screens],
            "blocks": blocks,
        }


def bounds(last, clear, change):
    require(last <= clear)
    limit = (END if change is None else change) * 1000
    result = {"loss": [max(0, limit - clear), max(0, limit - last)]}
    if change is None:
        return result | {"status": "unchanged", "stale": [0, 0]}
    status = "late" if last >= limit else "clear" if clear < limit else "uncertain"
    return result | {
        "status": status,
        "stale": [max(0, last - limit), max(0, clear - limit)],
    }


def inspect(name, row):
    frames = row["frames"]
    states = row["states"]
    require(len(frames) > 10 and frames[0][0] < 0 and frames[-1][0] > 550000)
    require(all(type(t) is int and type(d) is int and d >= 0 for t, d in frames))
    require(all(t + d < u for (t, d), (u, _) in pairwise(frames)))
    require(states[0] == [0, "exact"] and states[-1][1] == "blank")
    require(all(i < j < len(frames) and a != b for (i, a), (j, b) in pairwise(states)))
    at, start, end, why = row["closed"]
    previous = row["last_poll"]
    require(0 < previous < at <= start <= end and why is not None)
    require(
        due(name, row["arm"], previous) is None and why == due(name, row["arm"], at)
    )
    gap = max(b[0] - a[0] for a, b in pairwise(frames))
    if len(states) != 2:
        return {"status": "unresolved", "gap": gap}
    idx = states[1][0]
    left = frames[idx - 1][0]
    right = sum(frames[idx])
    require(right >= start)
    return bounds(left, right, CASES[name][0]) | {
        "gap": gap,
        "last": left,
        "clear": right,
    }


def verify(data):
    require(
        data["daemon"] == "dunst"
        and data["version"]
        and len(data["templates"]) == len(ARMS)
    )
    for template in data["templates"]:
        require(sorted(template.values()) == ["blank", "exact", "wrong"])
    seen = set()
    summary = {key: [] for key in ARMS}
    for block in data["blocks"]:
        name, rotation = block["case"], block["rotation"]
        require(
            name in CASES and 0 <= rotation < len(ARMS) and (name, rotation) not in seen
        )
        seen.add((name, rotation))
        expected = ARMS[rotation:] + ARMS[:rotation]
        require(tuple(x["arm"] for x in block["rows"]) == expected)
        for row in block["rows"]:
            summary[row["arm"]].append(inspect(name, row) | {"case": name})
    require(len(seen) == len(CASES) * len(ARMS))
    return summary


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--save", action="store_true")
    save = cli.parse_args().save
    data = measure() if save else json.loads(OUT.read_text())
    summary = verify(data)
    if save:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    for arm, rows in summary.items():
        print(arm, len(rows), sum(x["status"] == "late" for x in rows))


if __name__ == "__main__":
    main()
