"""Apply the actual offline queue tool to four months of observed product candidates."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from pao.core import require
from tools.turns_queue import MODES, Queue

from . import turns_interest as history

RESULT = history.OUT.with_name("turns-choice.json")
CAPS = (4, 8, 16, 32, 64, 128, 500)
SAMPLES = ("main", "closer")
NAMES = {"arrival": "fifo", "rotate": "rotate", "fresh": "fresh_cycle"}


def project(order, public):
    owner = {}
    ids = {}
    for w in sorted(order, key=order.get):
        owner.setdefault(w[0], len(owner) + 1)
        ids[w] = len(ids) + 1
    return [owner[w[0]] for w in ids], [[ids[w] for w in day] for day in public], ids


def play(owners, groups, valid, cap, mode):
    q = Queue(owners)
    saved = {}
    for d, day in enumerate(groups):
        chosen = q.select(day, [], cap, mode)
        require(len(chosen) == min(cap, len(set(day) - q.closed)))
        wins = [i for i in chosen if d in valid.get(i, ())]
        q.record(day, [], chosen, wins)
        saved.update(dict.fromkeys(wins, d))
    people = {owners[w - 1] for w in valid}
    reached = {owners[w - 1] for w in saved}
    return {
        "eligible": len(valid),
        "people": len(people),
        "checks": sum(q.tries.values()),
        "first": sum(d == valid[w][0] for w, d in saved.items()),
        "absent": len(valid) - len(saved),
        "never_served": len(people - reached),
        "lost_never_checked": sum(w not in q.tries for w in valid),
        "continuous": history.continuous(valid, saved),
    }


def analyze(samples, ref):
    out = {}
    for key in SAMPLES:
        order, public = samples[key]
        owners, groups, ids = project(order, public)
        out[key] = {}
        for kind in history.KINDS:
            valid = defaultdict(list)
            for day, group in enumerate(public):
                for w in group:
                    if history.qualify(w, day, kind):
                        valid[ids[w]].append(day)
            out[key][kind] = {}
            for cap in CAPS:
                arms = {mode: play(owners, groups, valid, cap, mode) for mode in MODES}
                if cap == 500 and kind in ref[key]:
                    for mode, orig in NAMES.items():
                        expected = ref[key][kind]["arms"][orig]
                        require(
                            all(
                                expected[k] == v
                                for k, v in arms[mode].items()
                                if k in expected
                            )
                        )
                out[key][kind][str(cap)] = arms
    return out


def measure(root):
    result = {}
    ref = json.loads(history.FOLLOW.read_bytes())
    for month in history.MONTHS:
        _, cases = history.archive(root / (month + ".csv.gz"), month)
        result[month] = analyze(cases, ref[month])
        print(month, "verified", flush=True)
    return result


def verify(data):
    ref = json.loads(history.FOLLOW.read_bytes())
    require(set(data) == set(history.MONTHS))
    for month, sections in data.items():
        require(set(sections) == set(SAMPLES))
        for key, kinds in sections.items():
            require(set(kinds) == set(history.KINDS))
            for kind, caps in kinds.items():
                require(set(caps) == set(map(str, CAPS)))
                for cap, arms in caps.items():
                    require(set(arms) == set(MODES))
                    for mode, r in arms.items():
                        require(r["eligible"] == arms["arrival"]["eligible"])
                        require(r["people"] == arms["arrival"]["people"])
                        require(
                            0
                            <= r["first"]
                            <= r["continuous"]
                            <= r["eligible"] - r["absent"]
                            <= r["checks"]
                            <= int(cap) * 14
                        )
                        require(0 <= r["never_served"] <= min(r["people"], r["absent"]))
                        require(0 <= r["lost_never_checked"] <= r["absent"])
                        if cap == "500" and kind in ref[month][key] and mode in NAMES:
                            expected = ref[month][key][kind]["arms"][NAMES[mode]]
                            require(
                                all(
                                    expected[k] == v
                                    for k, v in r.items()
                                    if k in expected
                                )
                            )


def canonical(x):
    return (json.dumps(x, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    require(not args.measure or args.archives)
    data = measure(args.archives) if args.archives else json.loads(RESULT.read_bytes())
    verify(data)
    if args.measure:
        with RESULT.open("xb") as f:
            f.write(canonical(data))
    require(canonical(data) == RESULT.read_bytes())
    print("Verified 672 aggregate results.")
