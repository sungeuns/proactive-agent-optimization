"""Offline timing sensitivity for the frozen Woo Clerk trace. No live callbacks."""

import argparse
import hashlib
import json
from collections import namedtuple
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/measured/catch-renew-clerk.json"
PLAN = ROOT / "research/catch-renew-sampling-plan.ko.md"
OUT = SOURCE.with_name("catch-renew-sampling.json")
INPUT = "ccb48e5e8b512fa581b5f744feb0e93828d623e1f783687094834d30d72d2b1c"
FIRST_PIN = "5714c21da7782cddec43029c47c88dee638a04cc5c5402c1f0e880e31f5717c8"
FIRST_RESULT = "d1f6f3f05940e63dfb34ced6ef2c60ea32fadd00adc63e23fd2d09f833ed460b"
PIN = "147bc7160a65f0f14f37f2789d569ce9ccf60301e00adb6d0481cd3ef6e22584"
RESULT = "ea61f66ae833156885fe56b670ecb0e91f3e0253342b4e864ca08284bed1b4d1"
ZONES = ("63122", "04524")
ANCHORS = (1, 4, 7, 9, 12)
BUDGET = 100000
PERIODS = (1000, 1500, 1750, 2000, 2500, 3000, 5000, 10000, 30000)
DELAYS = (0, 100, 250, 500, 1000, 1500, 2000)
ORDERS = ("first", "reverse", "parallel")
WAKE = ("none", "price", "changes", "up", "all")
Slot = namedtuple("Slot", "revision zone begin safe next_edit due")
Call = namedtuple("Call", "observed service")


def need(v):
    if not v:
        raise ValueError("Unexpected sampling trace")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(obj):
    return (
        json.dumps(obj, separators=(",", ":"), sort_keys=True, allow_nan=False) + "\n"
    ).encode()


def load():
    data = SOURCE.read_bytes()
    need(sha(data) == INPUT)
    doc = json.loads(data)
    raw = doc["raw"]
    canonical = (
        json.dumps(raw, separators=(",", ":"), allow_nan=False) + "\n"
    ).encode()
    need(sha(canonical) == doc["raw_sha256"])
    validate_source(raw)
    return raw["frames"]


def validate_source(raw):
    frames = raw["frames"]
    need(len(frames) == 12 and raw["versions"]["woocommerce"] == "11.4.1")
    previous = 0
    csv = {k: v.splitlines() for k, v in raw["csv"].items()}
    need(set(csv) == set(ZONES) and all(len(v) == 13 for v in csv.values()))
    for rev, f in enumerate(frames, 1):
        edit = f["edit"]
        need(previous < edit["at"])
        previous = edit["at"]
        need(len(f["zones"]) == 2)
        for j, r in enumerate(f["zones"]):
            p = r["sample"]
            t, u, fee, ok, end = p[3:]
            guest = r["guest"]
            need(p[:3] == ["PocketLab", "CL-101", ZONES[j]])
            need(
                ok in (0, 1)
                and type(u) is type(fee) is type(ok) is int
                and u > 0
                and fee >= 0
            )
            need(csv[ZONES[j]][rev] == ",".join(map(str, [*p[:3], rev, *p[3:]])))
            need(
                previous
                <= r["before"]
                <= t
                <= r["client_at"]
                <= guest["begin"]
                <= guest["start"]
                <= guest["finish"]
                < end
                == t + 30000
            )
            previous = guest["finish"]
            need(guest["counts"] == edit["counts"] == [1, 1, 1 - ok])
            need(
                guest["cart"] == ([201, u, fee, u + fee] if ok else [400])
                and guest["public"] == [u, True, True]
            )
            if rev > 1:
                old = frames[rev - 2]["zones"][j]["sample"]
                need(edit["rates"][j] == (fee != old[5]))
                need(
                    edit["changed"] == (["sale_price", "price"] if u != old[4] else [])
                )
            if rev in ANCHORS:
                need(ok and u + fee <= BUDGET)
            else:
                need(r["sync"] is None)
    events = decide(frames, {(rev, j) for rev in range(1, 13) for j in range(2)})
    facts = [
        (i, j)
        for i, f in enumerate(frames, 1)
        for j, r in enumerate(f["zones"])
        if r["sync"] == "ask"
    ]
    need(events == facts == [(4, 0), (9, 0), (9, 1)])
    return events


def decide(frames, accepted, ignore_holds=False):
    """Sequential decision at each paid return. Never treat a missing row as evidence."""
    result = []
    seen = [False, False]
    for rev, f in enumerate(frames, 1):
        for j, r in enumerate(f["zones"]):
            u, fee, ok = r["sample"][4:7]
            if rev not in ANCHORS:
                if (rev, j) in accepted and (ok or ignore_holds) and u + fee > BUDGET:
                    seen[j] = True
            elif (
                rev > 1
                and seen[j]
                and ok
                and u + fee <= BUDGET
                and r["guest"]["cart"] == [201, u, fee, u + fee]
            ):
                result.append((rev, j))
                seen[j] = False
    return result


def profiles(frames):
    return [
        [
            Call(z["sample"][3] - z["before"], z["client_at"] - z["before"])
            for z in f["zones"]
        ]
        for f in frames
    ]


def slots(frames):
    windows = []
    for rev, (frame, nxt) in enumerate(pairwise(frames), 1):
        if rev in ANCHORS:
            continue
        for j, r in enumerate(frame["zones"]):
            u, fee, ok = r["sample"][4:7]
            if not ok or u + fee <= BUDGET:
                continue
            due = next(t for t in ANCHORS if t > rev)
            windows.append(
                Slot(
                    rev,
                    j,
                    frame["edit"]["at"],
                    frame["zones"][-1]["guest"]["finish"],
                    nxt["edit"]["at"],
                    frames[due - 1]["zones"][j]["client_at"],
                )
            )
    need([(w.revision, w.zone) for w in windows] == [(3, 0), (8, 0), (8, 1)])
    return windows


def bounds(slot, call, mode):
    """Inclusive interval of permitted starts for one dedicated zone reader."""
    need(mode in ("whole", "read", "point"))
    if mode != "point":
        early = call.observed if mode == "read" else 0
        return slot.begin - early, min(slot.safe, slot.due) - call.service
    return slot.begin - call.observed, min(
        slot.next_edit - 1 - call.observed, slot.due - call.service
    )


def offsets(profile, order):
    need(order in ORDERS)
    first, second = profile
    if order == "parallel":
        return (0, 0), max(first.service, second.service)
    return (
        (0, first.service) if order == "first" else (second.service, 0)
    ), first.service + second.service


def phase_mask(start, stop, step, period, lower, upper):
    """Integer start phases hitting the inclusive window on at least one tick."""
    need(0 < period <= step and start < stop)
    mask = 0
    for tick in range(start, stop, step):
        a = max(lower, tick) - tick
        b = min(upper, stop - 1, tick + period - 1) - tick
        if a <= b:
            mask |= ((1 << (b + 1 - a)) - 1) << a
    return mask


def demand(start, stop, step, period):
    """Total launched rounds across integer phases, including unfinished last jobs."""
    return sum(min(period, stop - tick) for tick in range(start, stop, step))


def poll(start, stop, targets, profile, order, period, modes=("whole", "point")):
    delay, busy = offsets(profile, order)
    step = ((busy + period - 1) // period) * period
    rounds = demand(start, stop, step, period)
    result = {"rounds": rounds, "spacing": step}
    for key in modes:
        masks = []
        for w in targets:
            low, high = bounds(w, profile[w.zone], key)
            masks.append(
                phase_mask(
                    start, stop, step, period, low - delay[w.zone], high - delay[w.zone]
                )
            )
        first, a, b = masks
        result[key] = [
            first.bit_count(),
            a.bit_count(),
            b.bit_count(),
            (first & a & b).bit_count(),
            (first | a | b).bit_count(),
        ]
    return result


def polling(frames, targets, measured, modes=("whole", "point")):
    start = frames[0]["zones"][-1]["guest"]["finish"]
    end = frames[-1]["edit"]["at"]
    output = {}
    for order in ORDERS:
        rows = []
        for p in PERIODS:
            stats = [poll(start, end, targets, pr, order, p, modes) for pr in measured]
            n = len(measured) * p
            extra = sum(v["rounds"] for v in stats) * 2
            row = {
                "period": p,
                "cases": n,
                "calls": 10 * n + extra,
                "spacing": [
                    min(r["spacing"] for r in stats),
                    max(r["spacing"] for r in stats),
                ],
            }
            for key in modes:
                sums = [sum(x) for x in zip(*(v[key] for v in stats), strict=True)]
                row[key] = {
                    "per_target": sums[:3],
                    "three": sums[3],
                    "zero": n - sums[4],
                    "miss": n * 3 - sum(sums[:3]),
                    "three_range": [
                        min(r[key][3] for r in stats),
                        max(r[key][3] for r in stats),
                    ],
                }
            rows.append(row)
        output[order] = rows
    return output


def wakes(frames, rev, j, mode):
    need(rev > 1 and mode in WAKE)
    if mode == "all":
        return True
    if mode == "none":
        return False
    edit = frames[rev - 1]["edit"]
    if mode == "price":
        return bool(edit["changed"])
    now = frames[rev - 1]["zones"][j]["sample"]
    prior = frames[rev - 2]["zones"][j]["sample"]
    if mode == "changes":
        return bool(edit["changed"] or edit["rates"][j] or now[6] != prior[6])
    return any(now[k] > prior[k] for k in (4, 5, 6))


def signals(frames, targets, measured, mode, drop=(), delayed=(), delay=0, fixed=None):
    """A signal wakes a read of the current store. It carries no historic price."""
    queued = []
    for i, f in enumerate(frames, 1):
        if i in ANCHORS or i in drop:
            continue
        for j in range(2):
            if wakes(frames, i, j, mode):
                due = f["edit"]["at"] + (delay if i in delayed else 0)
                queued.append((due, j, i))
    return dispatch(frames, targets, measured, queued, fixed, ("whole", "point"))


def dispatch(frames, targets, measured, queued, fixed, modes):
    free = 0
    found = {key: set() for key in modes}
    work = 0
    for due, j, i in sorted(queued):
        start = max(due, free)
        cost = (fixed if fixed is not None else measured[i - 1])[j]
        free = start + cost.service
        work += cost.service
        for w in targets:
            if w.zone != j:
                continue
            for k, seen in found.items():
                low, high = bounds(w, cost, k)
                if low <= start <= high:
                    seen.add((w.revision, j))
    row = {"calls": 10 + len(queued), "extra_service_ms": work}
    for k, seen in found.items():
        outcomes = decide(frames, seen)
        row[k] = [int((i, j) in outcomes) for i, j in ((4, 0), (9, 0), (9, 1))]
        need(sum(row[k]) == len(outcomes))
    return row


def sensitivity(frames, targets, costs, delay, delayed):
    args = (frames, targets, costs, "up", (), delayed, delay)
    row = signals(*args)
    varied = [signals(*args, fixed=pr) for pr in costs]
    row["delay"] = delay
    row["all_profiles"] = {
        k: sum(sum(r[k]) == 3 for r in varied) for k in ("whole", "point")
    }
    return row


def timeline(frames, targets, measured):
    t0 = frames[0]["edit"]["at"]
    rows = []
    for rev, (f, pr) in enumerate(zip(frames, measured, strict=True), 1):
        edit = f["edit"]
        rows.append(
            {
                "revision": rev,
                "at": edit["at"] - t0,
                "last_cart": f["zones"][-1]["guest"]["finish"] - t0,
                "observed": [r["sample"][3] - t0 for r in f["zones"]],
                "cost": [list(q) for q in pr],
                "product": bool(edit["changed"]),
                "rates": edit["rates"],
                "held": edit["counts"][2],
            }
        )
    space = {}
    for k in ("whole", "point"):
        limits = []
        for pr in measured:
            widths = []
            for w in targets:
                a, b = bounds(w, pr[w.zone], k)
                widths.append(b - a + 1)
            limits.append(min(widths))
        space[k] = [min(limits), max(limits)]
    return {
        "frames": rows,
        "slots": [
            [w.revision, w.zone, w.safe - w.begin, w.next_edit - w.begin]
            for w in targets
        ],
        "service": {
            m: [min(ds), max(ds)]
            for m in ORDERS
            if (ds := [offsets(pr, m)[1] for pr in measured])
        },
        "phase_upper": space,
    }


def replay():
    need(sha(PLAN.read_bytes()) == PIN)
    frames = load()
    targets = slots(frames)
    costs = profiles(frames)
    base = {m: signals(frames, targets, costs, m) for m in WAKE}
    missing = {
        k: signals(frames, targets, costs, "up", drop=ds)
        for k, ds in (("3", (3,)), ("8", (8,)), ("both", (3, 8)))
    }
    all_calls = {(i, j) for i in range(1, 13) for j in range(2)}
    clean = decide(frames, all_calls)
    careless = decide(frames, all_calls, ignore_holds=True)
    need(set(clean) <= set(careless))
    first = {
        "source": INPUT,
        "plan": FIRST_PIN,
        "time": timeline(frames, targets, costs),
        "ground_truth": [list(v) for v in clean],
        "incorrect_if_holds_counted": [list(v) for v in careless if v not in clean],
        "signals": base,
        "lost": missing,
        "recovered": [sensitivity(frames, targets, costs, d, (3, 8)) for d in DELAYS],
        "lagged": [
            sensitivity(frames, targets, costs, d, range(1, 13)) for d in DELAYS
        ],
        "poll": polling(frames, targets, costs),
    }
    need(sha(encode(first)) == FIRST_RESULT)
    return {
        "plan": PIN,
        "policies": first,
        "read_poll": polling(frames, targets, costs, ("read",)),
        "outages": reconnect(frames),
        "queue": [buffered(frames, targets, costs, p) for p in (250, 500, 1000)],
    }


def history(frames, removed, numbered):
    """Pocket decision projection for a missing transfer vs an unobserved edit."""
    answer = []
    for zone in range(2):
        anchor = 1
        track = []
        for i, f in enumerate(frames, 1):
            if i in removed:
                continue
            source = f["zones"][zone]
            u, fee, ok = source["sample"][4:7]
            number = i if numbered else len(track) + 1
            track.append((number, ok and u + fee > BUDGET))
            if i > 1 and i in ANCHORS:
                prior = [r for r in track if r[0] >= anchor]
                need(ok and u + fee <= BUDGET and source["guest"]["cart"][0] == 201)
                if any(high for _, high in prior[:-1]):
                    value = "ask"
                    anchor = number
                elif len(prior) < number - anchor + 1:
                    value = "incomplete"
                else:
                    value = "skip"
                answer.append([i, zone, value])
    return sorted(answer)


def reconnect(frames):
    full = history(frames, (), True)
    need(
        full
        == [
            [i, j, frames[i - 1]["zones"][j]["sync"]]
            for i in ANCHORS[1:]
            for j in range(2)
        ]
    )
    cases = {}
    for key, missing in (("3", (3,)), ("8", (8,)), ("both", (3, 8))):
        no_job = history(frames, missing, False)
        transfer = history(frames, missing, True)
        cases[key] = {
            "not_collected": {
                "calls": 24 - 2 * len(missing),
                "outcomes": [r[2] for r in no_job],
            },
            "delivery_gap": {"calls": 24, "outcomes": [r[2] for r in transfer]},
            "full_resync": {"calls": 24, "outcomes": [r[2] for r in full]},
        }
    return cases


def buffered(frames, targets, costs, period):
    start = frames[0]["zones"][-1]["guest"]["finish"]
    end = frames[-1]["edit"]["at"]
    events = [
        (f["edit"]["at"], j, i)
        for i, f in enumerate(frames, 1)
        for j in range(2)
        if i not in ANCHORS and wakes(frames, i, j, "up")
    ]
    modes = ("whole", "read", "point")
    expected = len(costs) * period
    tallies = {k: {"three": 0, "miss": 0, "at_risk": [0, 0, 0]} for k in modes}
    for phase in range(period):
        queued = [(t + (start + phase - t) % period, j, i) for t, j, i in events]
        need(
            max(row[0] for row in queued) < end
            and len({(t, j) for t, j, _ in queued}) == len(queued)
        )
        for cost in costs:
            scores = dispatch(frames, targets, costs, queued, cost, modes)
            for k, count in tallies.items():
                bits = scores[k]
                count["three"] += int(sum(bits) == 3)
                count["miss"] += 3 - sum(bits)
                for which, kept in enumerate(bits):
                    count["at_risk"][which] += 1 - kept
    return {
        "period": period,
        "cases": expected,
        "calls": 10 + len(events),
        "queue_checks": demand(start, end, period, period) * len(costs),
        "scores": tallies,
    }


def edges(frames):
    """Limits for constant service pairs, complete integer phases and no skipped tick."""
    start = frames[0]["zones"][-1]["guest"]["finish"]
    end = frames[-1]["edit"]["at"]
    targets = slots(frames)
    pr = profiles(frames)
    result = {}
    for mode, order in (("whole", "parallel"), ("read", "first"), ("point", "first")):
        widths = []
        for pair in pr:
            intervals = [bounds(w, pair[w.zone], mode) for w in targets]
            widths.append(min(b - a + 1 for a, b in intervals))
        p = min(widths)
        need(max(offsets(pair, order)[1] for pair in pr) <= p)
        for period in (p, p + 1):
            captured = sum(
                poll(start, end, targets, pair, order, period, (mode,))[mode][3]
                for pair in pr
            )
            need((captured == len(pr) * period) == (period == p))
        result[mode] = (min(widths), max(widths))
    return result


def validate(doc):
    need(sha(PLAN.read_bytes().split("\n## 두 시간".encode())[0]) == FIRST_PIN)
    base = doc["policies"]
    need(sha(encode(base)) == FIRST_RESULT)
    need(doc["plan"] == PIN and base["source"] == INPUT)
    need(base["incorrect_if_holds_counted"] == [[7, 0], [7, 1]])
    for order in ORDERS:
        for p, primary, added in zip(
            PERIODS, base["poll"][order], doc["read_poll"][order], strict=True
        ):
            need(primary["period"] == added["period"] == p)
            need(
                primary["calls"] == added["calls"]
                and primary["spacing"] == added["spacing"]
            )
            n = primary["cases"]
            need(12 * p == n == added["cases"] and primary["calls"] >= 10 * n)
            last = None
            for entry in (primary["whole"], added["read"], primary["point"]):
                counts = entry["per_target"]
                need(entry["miss"] == 3 * n - sum(counts))
                need(
                    0
                    <= entry["three"]
                    <= min(counts)
                    <= max(counts)
                    <= n - entry["zero"]
                    <= n
                )
                if last:
                    need(
                        last["three"] <= entry["three"]
                        and last["miss"] >= entry["miss"]
                    )
                    need(
                        all(
                            a <= b
                            for a, b in zip(last["per_target"], counts, strict=True)
                        )
                    )
                last = entry
    for s in doc["queue"]:
        need(s["cases"] == 12 * s["period"])
        for count in s["scores"].values():
            need(count["miss"] == sum(count["at_risk"]))
            need(0 <= count["three"] <= s["cases"])
    need(sha(encode(doc)) == RESULT)
    return doc


def verify():
    buf = OUT.read_bytes()
    stored = json.loads(buf)
    validate(stored)
    need(buf == encode(replay()))
    edges(load())
    return stored


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    report = verify()
    print(
        "sampling",
        report["policies"]["ground_truth"],
        "period edges (ms)",
        edges(load()),
    )
    for name, example in report["policies"]["signals"].items():
        print(name, "calls", example["calls"], "confirmed", sum(example["whole"]))
