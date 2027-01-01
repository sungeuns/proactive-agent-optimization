"""Counterfactual scheduling on measured SSE arrivals, not new requests or screen traces."""

import json
from heapq import heappop, heappush
from pathlib import Path
from statistics import median

from docs.downloads import offerwatch_proof as proof

from . import catch_renew_proof_live as live

OUT = Path(__file__).resolve().parents[1] / "results/catch-renew-proof-fallback.json"
DELAYS = (0, 80, 180, 300)
METHODS = {
    # cadence in ticks for full only, age before probing for relay, full probe limit.
    "json": (0, 0, 0),
    "full120": (1, 0, None),
    "full240": (2, 0, None),
    **{
        f"after{age}_{cap or 'open'}": (0, age, cap)
        for age in (240, 300)
        for cap in (1, 4, None)
    },
}


def replay(row, method, delay, lookup):
    """Call lookup(i) only after committing to the ith full sample, even if unavailable."""
    proof.need(type(delay) is int and delay >= 0)
    cadence, threshold, limit = METHODS[method]
    base = row["base"] * 1000
    stream = row["logs"]["json"]
    shown = stream["shown"][0]
    _, confirmed, _, active = stream["reads"][-1]
    finish = base + 5000 - 180
    screen = proof.Display("json", 10, confirmed, finish, live.TTL)
    origin = confirmed
    pending = []
    relay_bytes = 0
    if not cadence:
        for i, (seen, _, packet) in enumerate(stream["events"]):
            relay_bytes += len(packet)
            heappush(pending, (max(shown, seen), 0, i, packet))
    asked = []
    missing = 0
    received = []
    processed = 0
    waiting = False

    def drain(before):
        nonlocal waiting, origin, processed
        while pending and pending[0][0] < min(before, screen.until):
            when, direct, _, packet = heappop(pending)
            if direct:
                waiting = False
                processed += 1
            stamp = json.loads(packet[6:-2])[1]
            # Two individually ordered paths can arrive out of order relative to each other.
            if stamp <= origin:
                continue
            live.process(
                "direct" if direct else "json",
                screen,
                active,
                packet,
                when,
            )
            origin = stamp

    for i, relative in enumerate(live.TICKS):
        slot = base + relative
        if slot < shown:
            continue
        drain(slot)
        if slot >= screen.until:
            break
        if cadence:
            if i % cadence:
                continue
        elif (
            waiting
            or (limit is not None and len(asked) >= limit)
            or slot - origin < threshold
        ):
            continue
        asked.append(relative)
        waiting = True
        # The trace has a full response at every grid point up to a possible
        # terminal silence. No payload or trace length enters the decision above.
        reply = lookup(i)
        if reply is None:
            missing += 1
            continue
        seen, _, packet = reply
        proof.need(
            slot <= seen and json.loads(packet[6:-2])[1] == row["checks"][i][0] >= slot
        )
        received.append(len(packet))
        heappush(pending, (seen + delay, 1, i, packet))

    drain(finish)
    return {
        "scheduled_ms": asked,
        "missing": missing,
        # A direct reply that closes the alert was processed on time.
        "late": len(received) - processed,
        "json_bytes": relay_bytes,
        "full_bytes": sum(received),
        "finish_ms": screen.until - base,
        "kept": screen.until == finish,
    }


def score(rows, method, delay):
    samples = []
    for row in rows:
        full = row["logs"]["direct"]["events"]

        def lookup(index, full=full):
            return full[index] if index < len(full) else None

        observed = replay(row, method, delay, lookup)
        if row["case"] in live.RAISE:
            raised = row["saves"][1][0][0] - row["base"] * 1000
            observed["lag"] = observed["finish_ms"] - raised
        observed["case"] = row["case"]
        samples.append(observed)
    safe = [s for s in samples if "lag" not in s]
    bad = [s["lag"] for s in samples if "lag" in s]
    spans = [max(0, t) for t in bad]
    held = [s for s in safe if s["case"] == "held"]
    return {
        "healthy_kept": sum(s["kept"] for s in safe),
        "held_kept": sum(s["kept"] for s in held),
        "held_finish_ms": [s["finish_ms"] for s in held],
        "held_attempts": [len(s["scheduled_ms"]) for s in held],
        "closed_before_raise": sum(t < 0 for t in bad),
        "unsupported_ms": {
            "median": median(spans),
            "max": max(spans),
            "total": sum(spans),
        },
        "attempts": sum(len(s["scheduled_ms"]) for s in samples),
        "missing": sum(s["missing"] for s in samples),
        "late": sum(s["late"] for s in samples),
        "full_bytes": sum(s["full_bytes"] for s in samples),
        "json_bytes": sum(s["json_bytes"] for s in samples),
        "total_bytes": sum(s["full_bytes"] + s["json_bytes"] for s in samples),
    }


def report(groups):
    rows = []
    for run, cases in zip(groups, (live.CASES, live.CASES[::-1]), strict=True):
        proof.need([row["case"] for row in run["rows"]] == list(cases))
        rows.extend(run["rows"])
    return {
        "trials": len(rows),
        "cap_ms": live.TTL,
        "scheduled_ms": list(live.TICKS),
        "extra_full_delay_ms": {
            str(d): {name: score(rows, name, d) for name in METHODS} for d in DELAYS
        },
    }


def recompute():
    from .catch_renew_proof import raw

    return report([raw(name) for name in ("first", "repeat")])


def main():
    result = recompute()
    proof.need(result == json.loads(OUT.read_bytes()))
    print(
        "Proof fallback",
        result["trials"],
        "trials",
        len(METHODS),
        "methods",
        len(DELAYS),
        "delays",
    )


if __name__ == "__main__":
    main()
