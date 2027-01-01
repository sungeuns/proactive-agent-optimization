"""Compare group signals and item-only echoes on a frozen international retail panel."""

import argparse
import hashlib
import json
from collections import Counter
from functools import cache

from tools.sale_times import require, unique

from . import boundary_history as old
from . import store_prices as source

OUT = source.ROOT / "results/carry-market.json"
PLAN = source.ROOT / "research/carry-market-plan.ko.md"
PIN = "556e6c1a9e10661d9ac890009e35bd118cb51f82eb8d854fd7f27196cd3a34f2"
WIDTHS = (5, 50)
METHODS = ("cut", "inside", "whole", "echo", "daily", "surge")
MODES = ("now", "loss", "peak", "late", "both")
FIELDS = ("first", "episode", "ever", "checked", "stale")
LAST = 255


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def path(values):
    """The seller knows past prices. The target is separate and local."""
    prior = values[0]
    require(prior > 0 and len(values) == 9)
    valid = cuts = goal = 0
    for i, p in enumerate(values[1:]):
        if p is None:
            continue
        valid |= 1 << i
        if p < prior:
            cuts |= 1 << i
        prior = p
        if source.qualifies(values[0], p, 20):
            goal |= 1 << i
    require((goal & -goal) & ~cuts == 0)
    return valid, cuts, goal


def transport(valid, cuts, signal, surge=0):
    """Each one-bit position is a row from that release, never a cached price."""
    repeat = (cuts | (cuts << 1)) & valid
    selective = cuts | (((cuts & surge) << 1) & valid)
    return cuts, repeat & signal, valid & signal, repeat, valid, selective


def first_run(goal):
    first = goal & -goal
    return goal & ~(goal + first)


def score(goal, sent, delayed):
    """Charge all qualifying candidates through the first successful check."""
    due = (sent & goal) << delayed & LAST
    success = due & goal
    hit = success & -success
    attempts = (due & (hit - 1)).bit_count() + bool(hit)
    return (
        int(bool(hit & (goal & -goal))),
        int(bool(hit & first_run(goal))),
        int(bool(hit)),
        attempts,
        attempts - bool(hit),
    )


@cache
def outcomes(goal, sent, missing):
    return (
        score(goal, sent, 0),
        score(goal, sent & ~missing, 0),
        score(goal, sent & ~8, 0),
        score(goal, sent, 1),
        score(goal, sent & ~missing, 1),
    )


def group(rows, missing, charge, freqs, surge=0):
    trigger = 0
    for _, cuts, _ in rows:
        trigger |= cuts
    emit = [0] * len(METHODS)
    for valid, cuts, goal in rows:
        bundles = transport(valid, cuts, trigger, surge)
        for j, sent in enumerate(bundles):
            emit[j] |= sent
            charge[j][1] += sent.bit_count()
            if goal:
                freqs[j][goal, sent, missing] += 1
    for j, sent in enumerate(emit):
        charge[j][0] += sent.bit_count()
        charge[j][2] += (sent & missing).bit_count()
        charge[j][3] += bool(sent & 8)


def via_hash(label):
    return hashlib.sha256(label.encode("ascii")).digest()


def widespread(rows):
    if not rows:
        return 0
    return sum(
        1 << i
        for i in range(8)
        if 10 * sum((cuts >> i) & 1 for _, cuts, _ in rows) >= len(rows)
    )


def replay(panel, width, markets):
    charge = [[0] * 4 for _ in METHODS]
    freqs = [Counter() for _ in METHODS]
    groups = 0
    activity = []
    for region, keys in enumerate(markets):
        surge = widespread(keys)
        activity.append([i + 1 for i in range(8) if surge & (1 << i)])
        for start in range(0, len(keys), width):
            groups += 1
            label = f"carry-market/{panel}/{region}/{width}/{start}"
            missing = sum(
                1 << i
                for i in range(8)
                if int.from_bytes(via_hash(f"{label}/{i}"), "big") % 5 == 0
            )
            group(keys[start : start + width], missing, charge, freqs, surge)
    report = {}
    for j, method in enumerate(METHODS):
        counts = [[0] * len(FIELDS) for _ in MODES]
        for args, n in freqs[j].items():
            for total, values in zip(counts, outcomes(*args), strict=True):
                for k, value in enumerate(values):
                    total[k] += n * value
        report[method] = {
            **dict(zip(("sent", "rows", "lost", "peak"), charge[j], strict=True)),
            "scores": {
                k: dict(zip(FIELDS, v, strict=True))
                for k, v in zip(MODES, counts, strict=True)
            },
        }
    return {"groups": groups, "methods": report, "surges": activity}


def run(name, files):
    scans = [source.scan(source.ROOT / "artifacts/steam", f)[0] for f in files]
    markets = [[] for _ in source.MARKETS]
    first = [0] * 8
    for key in sorted(scans[0], key=lambda k: via_hash(f"carry-market/{k}")):
        record = path([s.get(key) for s in scans])
        markets[key % len(markets)].append(record)
        goal = record[2]
        if goal:
            first[(goal & -goal).bit_length() - 1] += 1
    return {
        "first": first,
        "enrolled": list(map(len, markets)),
        "data": {str(w): replay(name, w, markets) for w in WIDTHS},
    }


def generate():
    files = old.manifest()
    return {
        "manifest": old.MANIFEST_HASH,
        "plan": digest(PLAN.read_bytes()),
        "panels": {
            name: run(name, files[i * 9 : i * 9 + 9])
            for i, name in enumerate(source.EVENTS)
        },
    }


def validate(data):
    old.manifest()
    prior = json.loads(old.REPORT.read_bytes(), object_pairs_hook=unique)["panels"]
    require(
        data["manifest"] == old.MANIFEST_HASH
        and data["plan"] == digest(PLAN.read_bytes())
    )
    require(list(data["panels"]) == list(source.EVENTS))
    for name, panel in data["panels"].items():
        require(panel["first"] == prior[name]["cuts"]["20"]["first"])
        require(panel["enrolled"] == prior[name]["registrations"])
        target = sum(panel["first"])
        require(list(panel["data"]) == list(map(str, WIDTHS)))
        for w, trial in panel["data"].items():
            require(
                trial["groups"]
                == sum((v + int(w) - 1) // int(w) for v in panel["enrolled"])
            )

            def arm(method, trial=trial):
                return trial["methods"][method]

            require(tuple(trial["methods"]) == METHODS)
            for method in METHODS:
                row = arm(method)
                require(row["sent"] <= row["rows"] <= row["sent"] * int(w))
                require(0 <= row["lost"] <= row["sent"] <= trial["groups"] * 8)
                require(0 <= row["peak"] <= trial["groups"])
                require(tuple(row["scores"]) == MODES)
                for mode, s in row["scores"].items():
                    require(
                        tuple(s) == FIELDS
                        and all(type(x) is int and x >= 0 for x in s.values())
                    )
                    require(s["first"] <= s["episode"] <= s["ever"] <= target)
                    require(s["checked"] == s["ever"] + s["stale"])
                    if mode in ("now", "loss", "peak"):
                        require(s["stale"] == 0)
                    else:
                        require(s["first"] == 0)
                    if mode == "now":
                        require(s["first"] == target)
                    if mode == "peak":
                        require(s["first"] == target - panel["first"][3])
            for key in ("sent", "lost", "peak"):
                require(arm("cut")[key] == arm("inside")[key] == arm("whole")[key])
            require(arm("cut")["sent"] <= arm("echo")["sent"] <= arm("daily")["sent"])
            require(
                arm("cut")["rows"]
                <= arm("inside")["rows"]
                <= arm("echo")["rows"]
                <= 2 * arm("cut")["rows"]
            )
            for key in ("sent", "rows"):
                require(arm("cut")[key] <= arm("surge")[key] <= arm("echo")[key])
            require(trial["surges"] == panel["data"]["5"]["surges"])
            for mode in MODES:
                for field in ("first", "episode", "ever"):
                    a, b, c, d, e, f = (arm(m)["scores"][mode][field] for m in METHODS)
                    require(a <= b <= c <= e and b <= d <= e and a <= f <= d)
                require(len({arm(m)["scores"][mode]["first"] for m in METHODS}) == 1)


def encode(data):
    return (json.dumps(data, indent=2) + "\n").encode()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    raw = OUT.read_bytes()
    data = json.loads(raw, object_pairs_hook=unique)
    validate(data)
    require(digest(raw) == PIN)
    if args.replay:
        require(encode(generate()) == raw)
    print(OUT.name, PIN)


if __name__ == "__main__":
    main()
