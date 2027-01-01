"""Reconstruct price changes and conservative bounds on removal from the screen."""

import json

from . import lantern_latch_close as lab
from . import lantern_latch_map as mapped
from . import lantern_latch_trial as pending
from .lantern_latch_run import FOCUS, PANELS, ROOT, base, need, route
from .lantern_route_trial import canonical, exact, frames, reference, state, timed

FILES = ("close", "map")
PINS = (
    "e9256e49d0d97961a4c38394724c0b8cb07513a78e55af8d3ed7d3147fa02ee5",
    "6a442bcba2e9001b79300d34f58db7f1a8b9195e3660c8af6a1515d65f69d06e",
)


def load(use_map):
    raw = (ROOT / f"results/measured/lantern-latch-{FILES[use_map]}.json").read_bytes()
    exact(base.digest(raw), PINS[use_map])
    data = json.loads(raw)
    need(raw == canonical(data))
    return data


def closing(arm, marker, pulse, expires, withdraw):
    sent = arm["sent"]
    rows = arm["samples"]
    need(sent < marker <= pulse and sent + 1100 < expires)
    samples = [[a, "exact" if tag == "99000" else tag, b] for a, tag, b in rows]
    outcome = frames([sent, samples], sent, sent + 1200)
    need(
        outcome["first"] < marker
        and outcome["gap"] <= 50
        and outcome["cleared"] is not None
    )
    last = max(a for a, t, b in samples if t == "exact")
    end = outcome["cleared"]
    need(last <= end < expires and rows[-1][1] == "blank")
    if withdraw:
        need(timed(arm["close"], pulse, end + 1) is None)
        need(arm["close"][0] <= end < sent + 1000)
    else:
        need("close" not in arm and outcome["visible"] >= 1000)
    return max(0, last - marker), end - marker, outcome["gap"]


def verify(data, use_map):
    exact(data["sources"], mapped.sources() if use_map else lab.sources())
    baseline = pending.load()
    for name in ("store", "before", "after"):
        exact(data[name], baseline[name])
    exact(len(data["templates"]), 4)
    for item in data["templates"]:
        exact(sorted(item.values()), sorted([*PANELS, "blank"]))
    exact(len(data["cases"]), len(lab.CHANGES) * 2)
    costs = {arm: {"lower": [], "blank": [], "early": 0} for arm in lab.ARMS}
    gaps = []
    sizes = []
    queries = []
    last = 0
    for i, row in enumerate(data["cases"]):
        before, after = lab.configs(i)
        exact(row["initial"], state(before))
        setup = timed(row["before"], last, row["proof"][0] + 1)
        exact(setup["ids"], [1, 2, 3, 4])
        (proof,) = timed(row["proof"], row["before"][2], row["edit"][0])
        first = reference(
            [row["proof"][0], proof, row["proof"][2]],
            before,
            FOCUS,
            row["before"][2],
            row["edit"][0],
        )
        exact(first, 99000)
        need(row["expires"] <= proof["at"] + 2000)
        saved = timed(row["edit"], row["proof"][2], row["truth"][0] + 1)
        marker = saved["done"]
        need(row["edit"][0] <= marker <= row["pulse"] <= row["read"][0])
        actual = timed(row["read"], row["pulse"], row["truth"][0] + 1)
        exact(actual, state(after))
        amount = reference(
            row["truth"], after, FOCUS, row["read"][2], row["truth"][2] + 1
        )
        changed = amount != first
        if use_map:
            report = row["map"]
            exact(report["state"], actual)
            board = mapped.board.advisory(actual, i * 2 + 2)
            exact(board, report["board"])
            sizes.append(len(route.encode(board)))
            queries.append(report["sql"])
            need(route.number(queries[-1], 0))
            exact(report["cancel"], changed)
            exact(row["choices"], [] if changed else ["unchanged"])
            cancel = changed
        else:
            expected = (["flat_rate:8"], ["flat_rate:8"], ["flat_rate:2"], [], [], [])
            exact(row["choices"], expected[i % len(expected)])
            cancel = not row["choices"] or "flat_rate:8" in row["choices"]
        decisions = {"timeout": False, "all": True, "read": changed, "scope": cancel}
        exact(sorted(row["arms"]), sorted(lab.ARMS))
        for j, name in enumerate(lab.ARMS):
            arm = row["arms"][name]
            exact(arm["screen"], (j - i) % 4)
            need(row["proof"][2] <= arm["sent"] < row["edit"][0])
            low, end, gap = closing(
                arm, marker, row["pulse"], row["expires"], decisions[name]
            )
            gaps.append(gap)
            if changed:
                costs[name]["lower"].append(low)
                costs[name]["blank"].append(end)
            elif decisions[name]:
                costs[name]["early"] += 1
        last = row["truth"][2]
    for stats in costs.values():
        exact(len(stats["blank"]), 6)
        stats["sum"] = sum(stats["blank"])
    return {
        "costs": costs,
        "max_gap": max(gaps),
        "bytes": sizes,
        "manager_sql": queries,
    }


if __name__ == "__main__":
    for variant in (False, True):
        print(FILES[variant], verify(load(variant), variant))
