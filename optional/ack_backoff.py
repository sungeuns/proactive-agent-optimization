"""Compare bounded, issue-relative retries with fixed-clock policies."""

import argparse
import json
from itertools import accumulate

from optional import ack_history as a
from optional import bell_history as b
from optional import bell_recover as r

OUT = b.OUT.with_name("ack-backoff.json")
H = a.H
HALF = H // 2
OFFSETS = {
    "backoff": tuple(accumulate((HALF, H, 2 * H, 4 * H, 8 * H, 8 * H))),
    "spread": tuple(HALF + i * 276 * 60 for i in range(6)),
    "flat": tuple(i * HALF for i in range(1, 7)),
}
FAULTS = (
    "clean",
    "loss50",
    "duplex",
    "silent12",
    "from0",
    "from12",
    "from18",
    "from0630",
    "from1830",
)
NAMES = (
    "none",
    "grid30",
    "grid30_ack",
    "clock1",
    "clock6",
    "flat",
    "flat_ack",
    "spread",
    "spread_ack",
    "backoff",
    "backoff_ack",
)
FIELDS = (*a.FIELDS[:-2], "backoff_gain", "backoff_loss")


def plans(w, index):
    plans = {k: [] for k in (*OFFSETS, "grid30", "clock1", "clock6")}
    for i, s in enumerate(w.pulses):
        t = s.time
        end = min(
            b.END, t + a.TTL, w.pulses[i + 1].time if i + 1 < len(w.pulses) else b.END
        )
        initial = a.Send(t, s.draw, a.draw(f"ack-v1/{index}/{t}"))
        # A particular station-period and absolute instant share the same loss draw.
        draws = {}
        for name, bucket in plans.items():
            times = [initial]
            if s.amount:
                if name in OFFSETS:
                    retry = (t + offset for offset in OFFSETS[name])
                elif name == "grid30":
                    nxt = (t // HALF + 1) * HALF
                    retry = range(nxt, nxt + 6 * HALF, HALF)
                else:
                    step = H if name == "clock1" else 6 * H
                    retry = range((t // step + 1) * step, end, step)
                for at in retry:
                    if at >= end:
                        break
                    if at not in draws:
                        draws[at] = a.Send(
                            at,
                            a.draw(f"retry-v1/{index}/{at}"),
                            a.draw(f"ack-v1/{index}/{at}"),
                        )
                    times.append(draws[at])
            bucket.append((s, end, times))
    return plans


def shifted(revs, start):
    # Use the existing 50% branch as a binary erasure mask.
    return [
        (
            s,
            end,
            [
                a.Send(
                    x.time,
                    0 if (x.time - start * H) % b.DAY < 12 * H else 99,
                    x.ack_draw,
                )
                for x in times
            ],
        )
        for s, end, times in revs
    ]


def wire(schedules, label, fault):
    route = label.removesuffix("_ack")
    if label == "none":
        route = "flat"
        mode = "none"
    elif label.endswith("_ack") or label.startswith("clock"):
        mode = "half" if fault == "duplex" else "ack"
    else:
        mode = "blind"
    revs = schedules[route]
    if fault.startswith("from"):
        start = {"from0630": 6.5, "from1830": 18.5}.get(fault, int(fault[4:]))
        revs = shifted(revs, start)
        fault = "loss50"
    if fault == "duplex":
        fault = "loss50"
    return a.channel(revs, fault, 1, mode)


def names(fault):
    return (
        ("clock1", "clock6", "flat_ack", "spread_ack", "backoff_ack")
        if fault.startswith("from")
        else NAMES
    )


def measure(w, index, stats):
    cap = w.amounts[0] - 20
    truth = b.episodes(w, cap)
    schedules = plans(w, index)
    for fault, rows in stats.items():
        scores = {}
        for name in rows:
            tape, counts = wire(schedules, name, fault)
            row = r.simulate(w, cap, truth, tape)
            scores[name] = (*counts, *row[:6])
        main = scores["backoff_ack"][FIELDS.index("both")]
        for label, score in scores.items():
            other = score[FIELDS.index("both")]
            b.sum_into(rows[label], (*score, int(main > other), int(main < other)))


def run():
    _, panels = b.load(b.history.ARCHIVE)
    stats = {f: {n: [0] * len(FIELDS) for n in names(f)} for f in FAULTS}
    for phase, group in zip(b.PHASES, panels["diesel"][1:], strict=True):
        for i, w in enumerate(group):
            measure(w, f"{phase}/{i}", stats)
        print(phase, flush=True)
    return {
        "sha256": b.history.DIGEST,
        "scenarios": {
            f: {n: dict(zip(FIELDS, v, strict=True)) for n, v in rows.items()}
            for f, rows in stats.items()
        },
    }


def verify(d):
    old = json.loads(a.OUT.read_bytes())["scenarios"]
    b.require(d["sha256"] == b.history.DIGEST and set(d["scenarios"]) == set(FAULTS))
    for fault, rows in d["scenarios"].items():
        b.require(set(rows) == set(names(fault)))
        main = rows["backoff_ack"]
        for name, v in rows.items():
            b.require(set(v) == set(FIELDS))
            b.natural(v.values())
            b.require(
                v["original"] == 172514 and v["original_in"] == main["original_in"]
            )
            b.require(v["messages"] == v["original"] + v["extra"] + v["reply"])
            b.require(v["extra_in"] <= v["extra"])
            b.require(
                v["stored"] + v["copies"] + v["expired"]
                == v["original_in"] + v["extra_in"]
            )
            b.require(
                v["reply_current"]
                <= v["reply_in"]
                <= v["reply"]
                <= v["stored"] + v["copies"]
            )
            b.require(11512 <= v["carts"] <= 46048 and v["both"] <= v["first"] <= 9389)
            b.require(
                main["both"] + v["backoff_loss"] == v["both"] + v["backoff_gain"] <= 996
            )
            if not name.startswith("clock"):
                b.require(v["extra"] <= 6 * v["original"])
            if name.endswith("_ack") or name.startswith("clock"):
                b.require(v["reply"] == v["stored"] + v["copies"])
                route = name.removesuffix("_ack")
                if route in rows:
                    b.require(
                        v["stored"] == rows[route]["stored"]
                        and v["extra"] <= rows[route]["extra"]
                    )
            else:
                b.require(v["reply"] == 0)
            if fault in old and name in ("none", "clock1", "clock6", "grid30"):
                key = {
                    "none": "none",
                    "clock1": "ack1",
                    "clock6": "ack6",
                    "grid30": "cap30m",
                }[name]
                b.require(all(v[k] == old[fault][key][k] for k in FIELDS[:-2]))
        if fault == "duplex":
            for n in ("none", "flat", "backoff", "spread", "grid30"):
                b.require(rows[n] == d["scenarios"]["loss50"][n])
            b.require(
                all(rows["clock6"][k] == old["loss50"]["half6"][k] for k in FIELDS[:-2])
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    d = json.loads(OUT.read_bytes())
    verify(d)
    if args.replay:
        b.require(run() == d)
    for f, rows in d["scenarios"].items():
        print(f, {k: (v["both"], v["messages"]) for k, v in rows.items()})


if __name__ == "__main__":
    main()
