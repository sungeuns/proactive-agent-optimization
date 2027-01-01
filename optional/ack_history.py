"""Estimate latest-only acknowledgments separately from private cart checks."""

import argparse
import hashlib
import json
from typing import NamedTuple

from optional import bell_history as b
from optional import bell_recover as r

OUT = b.OUT.with_name("ack-history.json")
H = r.H
TTL = 48 * H
LAG = r.LAG
FAULTS = ("clean", "loss50", "silent12")
POLICIES = {
    "none": (0, 0, False),
    "blind": (0, 0, False),
    "ack": (0, LAG, False),
    "last": (0, LAG, True),
    "half": (50, LAG, False),
    "blackhole": (100, LAG, False),
    "slow": (0, 12 * H, False),
}
FIELDS = (
    "original",
    "original_in",
    "extra",
    "extra_in",
    "reply",
    "reply_in",
    "reply_current",
    "stored",
    "copies",
    "expired",
    "messages",
    *r.FIELDS[:6],
    "gain",
    "loss",
)


class Send(NamedTuple):
    time: int
    draw: int
    ack_draw: int


def draw(key):
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") % 100


def revisions(w, index, step=H):
    result = []
    for i, s in enumerate(w.pulses):
        until = min(b.END, s.time + TTL)
        if i + 1 < len(w.pulses):
            until = min(until, w.pulses[i + 1].time)
        times = [Send(s.time, s.draw, draw(f"ack-v1/{index}/{s.time}"))]
        if s.amount:
            for t in range((s.time // step + 1) * step, until, step):
                times.append(
                    Send(t, draw(f"retry-v1/{index}/{t}"), draw(f"ack-v1/{index}/{t}"))
                )
        result.append((s, until, times))
    return result


def channel(revs, fault, step, policy):
    """Deliver to a durable mailbox even after the consumer has stopped."""
    loss, delay, optimize = POLICIES["blind" if policy == "cap" else policy]
    extra = original_in = extra_in = reply = reply_in = 0
    reply_current = stored = copies = expired = 0
    tape = []
    for s, until, times in revs:
        stop = b.END
        first = True
        expiry = min(b.END, s.time + TTL)
        for n, (at, fwd, rev) in enumerate(times):
            if policy == "cap" and n > 6:
                break
            repeat = int(at != s.time)
            if repeat:
                if policy == "none" or at >= stop:
                    break
                if at % step:
                    continue
                extra += 1
            arrival = at + LAG
            if arrival >= b.END or r.lost(fault, at, fwd, None, not repeat):
                continue
            original_in += 1 - repeat
            extra_in += repeat
            tape.append((arrival, repeat, s.time, s.amount))
            if arrival >= expiry:
                expired += 1
                continue
            stored += int(first)
            copies += int(not first)
            first = False
            if not delay:
                continue
            # Never use the unknown next publication to decide whether to reply.
            back = arrival + delay
            if optimize and (
                not s.amount or ((back + step - 1) // step) * step >= expiry
            ):
                continue
            reply += 1
            if rev < loss or back >= b.END:
                continue
            reply_in += 1
            if back < until and back < stop:
                reply_current += 1
                stop = back
    messages = len(revs) + extra + reply
    return tape, (
        len(revs),
        original_in,
        extra,
        extra_in,
        reply,
        reply_in,
        reply_current,
        stored,
        copies,
        expired,
        messages,
    )


def methods(fault):
    for mode in POLICIES:
        if mode == "none":
            yield mode, 6, mode
        elif (
            mode in ("blind", "ack", "last")
            or fault == "clean"
            or fault == "loss50"
            and mode == "half"
        ):
            yield mode + "6", 6, mode
            if mode in ("blind", "ack", "last"):
                yield mode + "1", 1, mode
    for mode in ("blind", "ack", "cap"):
        yield mode + "30m", "30m", mode


def measure(w, index, stats):
    fine = revisions(w, index, H // 2)
    revs = [
        (s, u, [times[0], *(t for t in times[1:] if t.time % H == 0)])
        for s, u, times in fine
    ]
    cap = w.amounts[0] - 20
    truth = b.episodes(w, cap)
    for fault, results in stats.items():
        blind = {}
        for label, h, mode in methods(fault):
            if h == "30m":
                tape, counts = channel(fine, fault, H // 2, mode)
            else:
                tape, counts = channel(revs, fault, h * H, mode)
            row = r.simulate(w, cap, truth, tape)
            if mode in ("none", "blind"):
                blind[h] = row[1]
            b.sum_into(
                results[label],
                (*counts, *row[:6], int(row[1] > blind[h]), int(row[1] < blind[h])),
            )


def run():
    _, panels = b.load(b.history.ARCHIVE)
    stats = {f: {k: [0] * len(FIELDS) for k, _, _ in methods(f)} for f in FAULTS}
    for phase, group in zip(b.PHASES, panels["diesel"][1:], strict=True):
        for i, w in enumerate(group):
            measure(w, f"{phase}/{i}", stats)
        print(phase, flush=True)
    return {
        "sha256": b.history.DIGEST,
        "scenarios": {
            f: {k: dict(zip(FIELDS, v, strict=True)) for k, v in data.items()}
            for f, data in stats.items()
        },
    }


def verify(d):
    b.require(d["sha256"] == b.history.DIGEST)
    old = json.loads(r.OUT.read_bytes())["scenarios"]
    b.require(set(d["scenarios"]) == set(FAULTS))
    for f, a in d["scenarios"].items():
        prior = old[f]
        b.require(set(a) == {k for k, _, _ in methods(f)})
        for k, h, mode in methods(f):
            v = a[k]
            b.require(set(v) == set(FIELDS))
            b.natural(v.values())
            b.require(
                v["original"] == prior["counts"]["sent"]
                and v["original_in"] == prior["counts"]["received"]
            )
            b.require(v["extra_in"] <= v["extra"] <= a["blind" + str(h)]["extra"])
            b.require(v["messages"] == v["original"] + v["extra"] + v["reply"])
            received = v["original_in"] + v["extra_in"]
            b.require(received == v["stored"] + v["copies"] + v["expired"])
            b.require(v["reply_current"] <= min(v["reply_in"], v["stored"]))
            b.require(v["reply_in"] <= v["reply"] <= received - v["expired"])
            b.require(
                11512 <= v["carts"] <= 4 * 11512
                and v["both"] <= 996
                and v["both"] <= v["first"] <= 9389
            )
            if mode == "cap":
                b.require(v["reply"] == 0 and v["extra"] <= 6 * v["original"])
                b.require(
                    v["both"] + v["loss"] == a["blind30m"]["both"] + v["gain"] <= 996
                )
            elif mode in ("none", "blind"):
                b.require(v["reply"] == v["gain"] == v["loss"] == 0)
                if h == 6:
                    row = prior["arms"]["none" if mode == "none" else "repeat6"]
                    b.require(
                        v["extra"] == row["sent"] and v["extra_in"] == row["received"]
                    )
                    b.require(
                        all(
                            v[j] == row[j]
                            for j in (
                                "first",
                                "both",
                                "carts",
                                "alerts",
                                "failed",
                                "same",
                            )
                        )
                    )
            else:
                other = a["blind" + str(h)]
                b.require(v["both"] + v["loss"] == other["both"] + v["gain"] <= 996)
                b.require(v["stored"] == other["stored"])
                if mode != "last":
                    b.require(v["reply"] == received - v["expired"])
                else:
                    std = a["ack" + str(h)]
                    b.require(
                        v["reply"] <= std["reply"]
                        and all(
                            v[j] == std[j]
                            for j in ("first", "both", "carts", "extra", "extra_in")
                        )
                    )
                if mode == "blackhole":
                    b.require(v["reply_in"] == 0 and v["extra"] == other["extra"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    d = json.loads(OUT.read_bytes())
    verify(d)
    if args.replay:
        b.require(run() == d)
    for f, data in d["scenarios"].items():
        print(f, {k: (v["messages"], v["both"]) for k, v in data.items()})


if __name__ == "__main__":
    main()
