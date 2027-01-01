"""What can a persistent watcher recover from sampled current prices alone?"""

import json
import sys
from collections import Counter
from pathlib import Path

from . import catch_cross as cross
from .catch_cross import DAY, GRID, ROOT, SPAN, encode, require, sha

PLAN = ROOT / "research/catch-cross-poll-plan.ko.md"
FILE = ROOT / "results/measured/catch-cross-poll.json"
PLAN_SHA = "713845572eee458ae986c3ced00e6f6f0d99ae780f1d3ff77d83e8921fe8541a"
PIN = "0408be8e7641c67aeb15adc8733072b36c579bf10710f531c4fd594dc064605d"
SPLIT = 181 * DAY - 600  # 1 July 2025, local midnight.
CUTS = (20, 0)
DAILY = (1, 2, 4, 8, 12, 24, 48, 96, 288, 1440)
FOCUSED = (1, 2, 3, 4, 6, 9, 12, 18, 36, 60, 90, 180)
STEPS = tuple(DAY // n for n in DAILY)
OFF_GRID = tuple(sorted({s * (SPAN // s + 1) for s in STEPS if SPAN % s}))
MASK = (1 << SPAN) - 1


def bindings():
    code = Path(__file__).read_bytes()
    pin = f'PIN = "{PIN}"'.encode()
    require(code.count(pin) == 1 and sha(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "panel": cross.PIN,
        "upstream": cross.bindings(),
        "program": sha(code.replace(pin, b'PIN = ""')),
    }


def observations(rows, wake, cut):
    """Bit 0 is the first price in [wake - 180, wake), bit 179 the last."""
    cap = rows[0][1] - cut
    left = wake - SPAN
    state = rows[0][1]
    bits = 0
    cursor = 0
    beyond = [state] * len(OFF_GRID)
    pair = [rows[0]]
    for t, value in rows[1:]:
        if t > wake:
            break
        for i, minutes in enumerate(OFF_GRID):
            if t <= wake - minutes:
                beyond[i] = value
        until = max(t - left, 0)
        if state > cap:
            bits |= (1 << until) - (1 << cursor)
        cursor, state = until, value
        pair = [pair[-1], (t, value)]
    if state > cap:
        bits |= (1 << SPAN) - (1 << cursor)
    affordable = state <= cap
    # A return with two affordable prices can hide an intervening spike.
    entry = None
    prior = rows[0][1]
    for t, value in pair:
        if value > cap:
            entry = None
        elif prior > cap:
            entry = t
        prior = value
    pair_vote = entry is not None and entry > left
    at, current = cross.target(rows, cap, wake)
    require(
        current == state
        and (at is not None and at > left) == (affordable and bits != 0)
    )
    return (bits, affordable, pair_vote, tuple(x > cap for x in beyond))


def counts():
    """Compress equal observation patterns before applying each schedule."""
    _, grouped = cross.group()
    bins = {cut: (Counter(), Counter()) for cut in CUTS}
    for seq in grouped["Unleaded"].values():
        rows = cross.timeline(seq, Counter())
        times = [t for t, _ in rows]
        for wake in GRID:
            history = cross.enroll(rows, times, wake)
            if isinstance(history, str):
                continue
            for cut in CUTS:
                key = observations(history, wake, cut)
                bins[cut][int(wake >= SPLIT)][key] += 1
    return bins


def learned(train):
    # Pick the first maximizing interior minute using only misses at the boundary.
    scores = [0] * SPAN
    for (bits, affordable, _, _), n in train.items():
        if affordable and not bits & 1:
            for j in range(1, SPAN):
                if bits & (1 << j):
                    scores[j] += n
    return max(range(1, SPAN), key=scores.__getitem__)


def schedule(custom=None):
    """Return (queries after enrollment, witness mask, optional earlier sample)."""
    out = {"high": (1, MASK, None), "pair": (1, 0, None)}
    for n, step in zip(DAILY, STEPS, strict=True):
        # Exactly divisible spacing includes a sample exactly on the left boundary.
        mask = sum(1 << (SPAN - i) for i in range(step, SPAN + 1, step))
        index = OFF_GRID.index(step * (1 + SPAN // step)) if SPAN % step else None
        out[f"day{n}"] = (n, mask, None)
        out[f"seen{n}"] = (n, mask, index)
    for n in FOCUSED:
        mask = sum(1 << j for j in range(0, SPAN, SPAN // n))
        out[f"edge{n}"] = (n + 1, mask, None)
    if custom is not None:
        require(0 < custom < SPAN)
        out["selected"] = (3, 1 | (1 << custom), None)
    return out


def evaluate(table, custom=None):
    actual = sum(n for (b, a, _, _), n in table.items() if b and a)
    size = sum(table.values())
    outcomes = {}
    for name, (reads, mask, earlier) in schedule(custom).items():
        focus = name.startswith("edge") or name == "selected"
        tp = fp = pair_alone = ours_alone = extra_pair = extra_ours = saved = 0
        for (bits, affordable, pair, beyond), n in table.items():
            witness = bits & mask
            if focus and witness:
                # Keep the first observed excess, skip later checks except the final one.
                first = witness & -witness
                saved += n * (mask & -2 * first).bit_count()
            if not affordable:
                continue
            vote = (
                pair
                if name == "pair"
                else bool(witness) or (earlier is not None and beyond[earlier])
            )
            if bits:
                tp += n * vote
                pair_alone += n * (pair and not vote)
                ours_alone += n * (vote and not pair)
            else:
                fp += n * vote
                extra_pair += n * (pair and not vote)
                extra_ours += n * (vote and not pair)
        outcomes[name] = {
            "tp": tp,
            "miss": actual - tp,
            "fp": fp,
            "reads": reads,
            "total": size * reads - saved,
            "tp_pair_only": pair_alone,
            "tp_method_only": ours_alone,
            "fp_pair_only": extra_pair,
            "fp_method_only": extra_ours,
        }
    return {"watches": size, "eligible": actual, "outcomes": outcomes}


def replay():
    grids = {}
    for cut, (train, holdout) in counts().items():
        custom = learned(train)
        grids[str(cut)] = {
            "selected_minutes_before_return": SPAN - custom,
            "all": evaluate(train + holdout),
            "test": evaluate(holdout, custom),
        }
    return {"sources": bindings(), "grids": grids}


def audit(data):
    reference = cross.read()["fuels"]["Unleaded"]
    require(encode(data["sources"]) == encode(bindings()))
    require(set(data["grids"]) == set(map(str, CUTS)))
    for cut, grid in data["grids"].items():
        custom = SPAN - grid["selected_minutes_before_return"]
        baseline = reference["grid"][cut]["0"]
        require(grid["all"]["watches"] == reference["stats"]["included"])
        require(grid["all"]["eligible"] == baseline["eligible"])
        require(0 < grid["test"]["watches"] < grid["all"]["watches"])
        for label in ("all", "test"):
            result = grid[label]
            n, yes = result["watches"], result["eligible"]
            arms = result["outcomes"]
            plans = schedule(custom if label == "test" else None)
            require(arms.keys() == plans.keys())
            require(0 < yes <= n)
            for name, row in arms.items():
                require(all(type(x) is int and x >= 0 for x in row.values()))
                require(row["tp"] + row["miss"] == yes and row["fp"] <= n - yes)
                for vote in ("tp", "fp"):
                    common = row[vote] - row[vote + "_method_only"]
                    require(
                        common == arms["pair"][vote] - row[vote + "_pair_only"] >= 0
                    )
                require(row["reads"] == plans[name][0])
                if name.startswith("edge") or name == "selected":
                    require(2 * n <= row["total"] <= row["reads"] * n)
                else:
                    require(row["total"] == row["reads"] * n)
                if name != "pair" and not name.startswith("seen"):
                    require(row["fp"] == 0)
                if name in ("high", "edge180", "day1440", "seen1440"):
                    require(row["tp"] == yes)
            for day, step in zip(DAILY, STEPS, strict=True):
                observed = arms[f"seen{day}"]
                certain = arms[f"day{day}"]
                if not SPAN % step:
                    require(observed == certain)
                require(observed["tp"] >= certain["tp"])
            for name, ref in (("pair", "pair"), ("high", "high"), ("seen1", "seen")):
                row = arms[name]
                if label == "all":
                    require([row["tp"], row["fp"], 0] == baseline["outcomes"][ref])


def read():
    raw = FILE.read_bytes()
    require(sha(raw) == PIN)
    data = json.loads(raw)
    require(encode(data) == raw)
    audit(data)
    return data


if __name__ == "__main__":
    require(sys.argv[1:] in ([], ["--replay"]))
    data = read()
    if sys.argv[1:]:
        require(encode(replay()) == encode(data))
    for cut, grid in data["grids"].items():
        print(cut, grid["all"]["eligible"], grid["all"]["outcomes"]["edge1"])
