"""Post-hoc single-desktop timing control for the parallel Dunst study."""

import argparse
import json
import time
from itertools import pairwise

from optional import notice_screen as study

OUT = study.OUT.with_name("notice-screen-solo.json")
LEADS = (0, 1, 2, 3, 5, 8, 15)
REPEATS = 14
CHANGE = 100


def trial(screen, lead):
    require = study.require
    require(screen.state() == "blank")
    row = {"lead": lead, "states": [], "frames": [], "closed": None, "previous": None}
    identifier = screen.send(timeout=5000)
    until = study.us() + 1500000
    while screen.state() != "exact":
        require(study.us() < until)
        time.sleep(0.002)
    zero = study.us() + 5000
    target = (CHANGE - lead) * 1000
    while study.us() - zero < 150000:
        study.observe(screen, row, zero)
        if row["closed"] is None:
            at = study.us() - zero
            if at >= target:
                screen.close(identifier)
                row["closed"] = [at, study.us() - zero]
            else:
                row["previous"] = at
        time.sleep(0.0001)
    require(screen.state() == "blank")
    return row


def schedule():
    for i in range(REPEATS):
        pos = i % len(LEADS)
        yield from LEADS[pos:] + LEADS[:pos]


def measure():
    with study.n.desktop() as screen:
        screen.calibrate()
        tool, _, version, _ = screen.notify.GetServerInformation(timeout=2)
        runs = [trial(screen, lead) for lead in schedule()]
        return {
            "daemon": str(tool),
            "version": str(version),
            "template": screen.templates,
            "runs": runs,
        }


def verify(data):
    require = study.require
    require(data["daemon"] == "dunst" and data["version"])
    require(sorted(data["template"].values()) == ["blank", "exact", "wrong"])
    out = {k: [] for k in LEADS}
    for row, k in zip(data["runs"], schedule(), strict=True):
        require(row["lead"] == k)
        at, after = row["closed"]
        require(0 < row["previous"] < (CHANGE - k) * 1000 <= at <= after)
        stamps = row["frames"]
        states = row["states"]
        require(stamps[0][0] < 0 and stamps[-1][0] > 130000)
        require(all(type(t) is int and type(d) is int and d >= 0 for t, d in stamps))
        require(all(a + d < b for (a, d), (b, _) in pairwise(stamps)))
        require(states[0] == [0, "exact"] and states[-1][1] == "blank")
        require(
            all(i < j < len(stamps) and a != b for (i, a), (j, b) in pairwise(states))
        )
        if len(states) != 2:
            out[k].append({"status": "unresolved"})
            continue
        cut = states[1][0]
        last = stamps[cut - 1][0]
        clear = sum(stamps[cut])
        require(clear >= at)
        out[k].append(study.bounds(last, clear, CHANGE))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    save = parser.parse_args().save
    data = measure() if save else json.loads(OUT.read_text())
    answer = verify(data)
    if save:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    for lead, values in answer.items():
        print(lead, [x["status"] for x in values])
