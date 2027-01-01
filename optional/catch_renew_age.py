"""Post-hoc latency sensitivity on Runner's confirmed displays, without new trials."""

import hashlib
import json
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from statistics import median

RAW = Path(__file__).resolve().parents[1] / "results/measured/catch-renew-runner.json"
PIN = "20ad2adfc8c712382e1b23fd8fa81cbc5318639fd9e1aebc156e0592f23a7fca"
AGES = (100, 250, 500, 1000, 2000, 3000)
DEADLINES = (2000, 3000, 4000, 5000, 6000, 8000)
POLICIES = ("batch", "reverse", "stream", "instant")
MODES = ("html", "offers", "early", "late", "both", "text", "marked", "csv")


def need(ok):
    if not ok:
        raise ValueError("Unexpected Runner timing evidence")


@dataclass(frozen=True)
class Event:
    case: int
    mode: str
    zone: str
    reentry: bool
    begin: int
    finish: int
    send: int
    first: int
    sustained: int
    done: int

    @property
    def age(self):
        return self.send - self.finish


def read():
    data = RAW.read_bytes()
    need(hashlib.sha256(data).hexdigest() == PIN)
    return json.loads(data)


def confirmed(c, r):
    step = c["steps"][3]
    t = step["capture"]["t"]
    area = ("63122", "04524").index(r["zone"])
    first_cart = c["steps"][0]["carts"][area]["cart"]
    need(first_cart[0] == 201)
    cart = r["fresh"]
    need(
        len(c["steps"]) == 4
        and cart["cart"] == step["carts"][area]["cart"] == [201, 96000, 4000, 100000]
    )
    need(
        r["card"]["revision"] == step["revision"]
        and r["card"]["total"] == cart["cart"][-1]
    )
    need(
        r["card"]["sku"] == "CL-101" and r["after"] == "empty" and r["quote"] == "ready"
    )
    need([tag for tag, _ in r["frames"]] == ["blank", "expected", "blank"])
    samples = r["frames"][1][1]
    gaps = [b - a for a, b in pairwise(samples)]
    need(
        gaps and min(gaps) > 0 and max(gaps) <= 150 and samples[-1] - samples[0] >= 1000
    )
    need(
        r["evidence"]
        == [samples[0], samples[-1], len(samples), max(gaps), step["revision"]]
    )
    need(
        t <= r["received"] <= cart["begin"] <= cart["finish"] <= r["send"] <= samples[0]
    )
    need(
        samples[-1]
        <= r["close"]
        <= r["frames"][-1][1][0]
        <= r["done"]
        < t + 8000
        <= r["card"]["until"]
    )
    # Use the first qualifying sample, not first + 1000 or the last sample.
    sustained = next(x for x in samples if x >= samples[0] + 1000)
    return Event(
        c["index"],
        r["mode"],
        r["zone"],
        first_cart[-1] <= 100000,
        cart["begin"] - t,
        cart["finish"] - t,
        r["send"] - t,
        samples[0] - t,
        sustained - t,
        r["done"] - t,
    )


def groups(doc):
    out = []
    calls = 0
    for shop in doc["main"]:
        for case in shop["cases"]:
            queried = [r for r in case["lanes"] if "fresh" in r]
            calls += len(queried)
            if not queried:
                continue
            # Cart changed to 105,000. Do not reschedule a rejection.
            if case["index"] == 9:
                need(
                    len(queried) == 10
                    and all(
                        r["fresh"]["cart"][-1] == 105000
                        and r["quote"] == "skip"
                        and "send" not in r
                        for r in queried
                    )
                )
                continue
            need(all(r["ack"] == "confirmed" for r in queried))
            events = [confirmed(case, r) for r in queried]
            need(
                all(
                    a.finish <= b.begin and a.send <= b.send
                    for a, b in pairwise(events)
                )
            )
            need(
                max(r["received"] for r in case["lanes"])
                <= queried[0]["fresh"]["begin"]
            )
            need(events[-1].finish <= events[0].send)
            out.append(events)
    need(calls == 76 and [len(g) for g in out] == [5, 5, 10, 10, 10, 10, 16])
    return out


def shifted(group, policy, *, rotation=0, overhead=0):
    """Reverse or rotate only cart slots; stream removes the wait for later carts."""
    need(policy in (*POLICIES, "rotate") and type(overhead) is int and overhead >= 0)
    need(not overhead or policy == "stream")
    need(not rotation or policy == "rotate")
    output = []
    for i, e in enumerate(group):
        ticket = e
        if policy == "reverse":
            ticket = group[-i - 1]
        if policy == "rotate":
            ticket = group[(i + rotation) % len(group)]
        delta = 0
        if policy == "stream":
            delta = ticket.finish - group[-1].finish + overhead
        if policy == "instant":
            delta = ticket.finish - e.send
        entry = replace(
            e,
            begin=ticket.begin,
            finish=ticket.finish,
            send=e.send + delta,
            first=e.first + delta,
            sustained=e.sustained + delta,
            done=e.done + delta,
        )
        need(entry.age >= 0)
        output.append(entry)
    return output


def timeline(batches, policy, **kw):
    return [x for group in batches for x in shifted(group, policy, **kw)]


def counts(events, deadline=8000, age=None):
    # Inclusive age limit at dispatch. Exclusive business deadline, from D.
    kept = [e for e in events if age is None or e.age <= age]
    return {
        "excluded_age": len(events) - len(kept),
        "first": sum(x.first < deadline for x in kept),
        "sustained": sum(x.sustained < deadline for x in kept),
        "done": sum(x.done < deadline for x in kept),
    }


def by_mode(events, age):
    return {
        mode: counts([e for e in events if e.mode == mode], age=age)["done"]
        for mode in MODES
    }


def rotations(batches, age=500):
    # One full cycle per case. Weight each slot by 1 / size of its own case.
    values = {mode: Fraction() for mode in MODES}
    for g in batches:
        for shift in range(len(g)):
            for event in shifted(g, "rotate", rotation=shift):
                if event.age <= age:
                    values[event.mode] += Fraction(1, len(g))
    return {m: str(v) for m, v in values.items()}


def study(batches):
    output = {}
    original = timeline(batches, "batch")
    for policy in POLICIES:
        rows = timeline(batches, policy)
        waits = [e.age for e in rows]
        reentered = [e for e in rows if e.reentry]
        output[policy] = {
            "age_ms": [min(waits), median(waits), max(waits)],
            "lost_age": [counts(rows, age=a)["excluded_age"] for a in AGES],
            "lost_reentry": [counts(reentered, age=a)["excluded_age"] for a in AGES],
            "kept_500": by_mode(rows, 500),
            "also_eligible_in_batch_500": sum(
                a.age <= 500 and b.age <= 500
                for a, b in zip(original, rows, strict=True)
            ),
            "first_ms": [
                min(e.first for e in rows),
                median(e.first for e in rows),
                max(e.first for e in rows),
            ],
            "done_ms": [
                min(e.done for e in rows),
                median(e.done for e in rows),
                max(e.done for e in rows),
            ],
            "age_at_first_ms": [
                min(e.first - e.finish for e in rows),
                median(e.first - e.finish for e in rows),
                max(e.first - e.finish for e in rows),
            ],
            "deadlines": {str(t): counts(rows, t) for t in DEADLINES},
            "joint_done": {
                str(a): [counts(rows, t, a)["done"] for t in DEADLINES] for a in AGES
            },
        }
    output["rotate_expected_500"] = rotations(batches)
    output["stream_extra_ms"] = {
        str(u): counts(timeline(batches, "stream", overhead=u), age=100)["done"]
        for u in (0, 25, 50, 75, 100)
    }
    return {
        "age_caps_ms": list(AGES),
        "deadlines_ms": list(DEADLINES),
        "confirmed": sum(len(g) for g in batches),
        "reentry": sum(e.reentry for g in batches for e in g),
        "results": output,
    }


if __name__ == "__main__":
    print(json.dumps(study(groups(read())), separators=(",", ":")))
