"""Private Dunst displays for a known synthetic expiry. No live notification bus."""

import argparse
import json
import random
import time
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

from optional.woo.screen import Session, decode, encode
from pilot.display import grade

REPORT = Path(__file__).resolve().parents[1] / "results/wake-display.json"
POLICIES = ("fixed", "cap", "guard", "full")
ASK = 70


def assignments():
    rng = random.Random(90217)
    rounds = []
    for pair in [(120, 325), (230, 500)]:
        cases = [(budget, p) for budget in pair for p in POLICIES]
        rng.shuffle(cases)
        for i in range(8):
            rounds.append(cases[i:] + cases[:i])
    rng.shuffle(rounds)
    return rounds


def timeout(policy, left):
    if left <= 0:
        return None
    if policy == "fixed":
        return 360
    if policy == "cap":
        return min(360, left)
    if policy == "guard":
        return min(360, left - 55) if left >= 195 else None
    if policy == "full":
        return 360 if left >= 415 else None
    raise ValueError(policy)


def trial(screens, allocation):
    from optional.native_trials import check_drift, ms, now, observe

    wall, steady = now(), ms()
    zero = wall + 50
    series = [[] for _ in screens]
    entries = []
    while now() < zero + 740:
        observe(screens, series, zero)
        if not entries and now() >= zero + ASK:
            for screen, (budget, p) in zip(screens, allocation, strict=True):
                at = now() - zero
                ttl = timeout(p, ASK + budget - at)
                if ttl is not None:
                    screen.send("woo_exact", timeout=ttl)
                entries.append(
                    {
                        "budget": budget,
                        "policy": p,
                        "at": at,
                        "timeout": ttl,
                        "done": now() - zero,
                    }
                )
        time.sleep(0.004)
    check_drift(wall, steady)
    for entry, samples in zip(entries, series, strict=True):
        entry["screen"] = encode(samples)
    return entries


def run():
    data = []
    with ExitStack() as stack:
        screens = Session(stack).screens
        for i, allocation in enumerate(assignments()):
            data.append(trial(screens, allocation))
            print(i + 1, flush=True)
    return data


def inspect(entry):
    end = ASK + entry["budget"]
    samples = decode(entry["screen"])
    score = grade(samples=samples, start=0, end=end, max_gap=30)
    exact = [t for t, state in samples if state == "exact"]
    last = exact[-1] if exact else None
    clear = next(
        (t for t, s in samples if s == "blank" and last is not None and t > last), None
    )
    if not score["coverage"] or set(score["flags"]) - {"visible_at_or_after_end"}:
        state = "invalid"
    elif entry["timeout"] is None:
        state = "invalid" if exact else "suppressed"
    elif last is None:
        state = "missing"
    elif last >= end:
        state = "late"
    elif clear is not None and clear < end:
        state = "cleared"
    else:
        state = "uncertain"
    return {
        "state": state,
        "span": last - exact[0] if exact else None,
        "last": last - end if exact else None,
        "clear": clear - end if clear is not None else None,
    }


def audit(data):
    results = {}
    for group, allocation in zip(data, assignments(), strict=True):
        previous = ASK
        for entry, (budget, p) in zip(group, allocation, strict=True):
            if (entry["budget"], entry["policy"]) != (budget, p):
                raise ValueError("Changed assignment")
            at = entry["at"]
            if (
                not previous <= at <= entry["done"]
                or timeout(p, ASK + budget - at) != entry["timeout"]
            ):
                raise ValueError("Changed decision")
            previous = entry["done"]
            result = inspect(entry)
            results.setdefault((budget, p), []).append(result)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", type=Path)
    parser.add_argument("--source", type=Path, default=REPORT)
    args = parser.parse_args()
    if args.record:
        data = run()
        audit(data)
        with args.record.open("a+") as out:
            if out.tell():
                raise FileExistsError(args.record)
            json.dump(data, out, separators=(",", ":"))
            out.write("\n")
    else:
        data = json.loads(args.source.read_bytes())
    for key, group in sorted(audit(data).items()):
        spans = [r["span"] for r in group if r["span"] is not None]
        print(
            key,
            dict(Counter(r["state"] for r in group)),
            "span ms",
            (min(spans), max(spans)) if spans else "-",
        )
