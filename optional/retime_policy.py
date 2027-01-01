"""Adversarial recheck policies after a seller revises an initially true appointment.

No requests are made. Synthetic times are integer seconds. Replay of optional
historical inputs needs the six local, digest-checked City Market Shops files.
"""

import argparse
import itertools
import json
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from optional import activation_history as archival

OUT = Path(__file__).resolve().parents[1] / "results/retime-policy.json"
OLD = 600
GAP = 30
RESERVE = 6
TRAIN = (59, 113, 162, 251, 331, 406, 486, 551)
TEST = (72, 122, 192, 270, 356, 438, 523, 570)
LENGTHS = (8, 30, 180, 540)
DELAYS = (None, 2, 12, 45, 65)
WEIGHT = len(DELAYS) ** 3
PERIODIC = ("agenda", "retime", "late2", "allowlast", "slowbase", "slow")
METHODS = (
    "old",
    "clock",
    "earlier",
    "audit",
    "chain",
    "revision",
    "protected",
    *PERIODIC,
)
METRICS = ("ready", "used", "opened", "fast", "second", "cancel_get")
FAMILIES = (
    "steady",
    "moved",
    "tight",
    "deeper",
    "tie",
    "back",
    "middle",
    "zigzag",
    "cancel",
    "resume",
    "twice",
    "postpone",
)
ARCHIVES = tuple(f"citymarketshops-{v}.csv" for v in (675, 681, 682, 689, 695, 696))


def check(ok):
    if not ok:
        raise ValueError("Inconsistent correction schedule or observation")


@dataclass(frozen=True)
class Edit:
    read: int
    old: int | None
    new: int | None
    serial: int


def series(family, x):
    """Publisher's full history. A cancellation can be followed by a new schedule."""
    middle = (OLD + x) // 2
    actions = {
        "steady": (),
        "moved": ((15, x),),
        "tight": ((x - 10, x),),
        "deeper": ((15, middle), (40, x)),
        "tie": ((15, middle), (15, x)),
        "back": ((15, x), (x - 12, OLD)),
        "middle": ((15, x), (x - 12, middle)),
        "zigzag": ((15, x), (x - 22, middle), (x - 12, x + 5)),
        "cancel": ((15, x), (x - 12, None)),
        "resume": ((15, x), (x - 22, None), (x - 12, OLD)),
        "twice": ((15, x), (x - 12, middle), (middle - 6, OLD)),
        "postpone": ((15, 840),),
    }
    prev = OLD
    edits = []
    for i, (read, new) in enumerate(actions[family], 1):
        check((prev is None or read < prev) and (new is None or read < new))
        check(not edits or edits[-1].read <= read)
        edits.append(Edit(read, prev, new, i))
        prev = new
    return tuple(edits)


def arrangements(edits, clean):
    if clean:
        yield [(e.read + 2, e) for e in edits], WEIGHT
        return
    for choices in itertools.product(DELAYS, repeat=len(edits)):
        events = [
            (e.read + d, e)
            for e, d in zip(edits, choices, strict=True)
            if d is not None
        ]
        yield sorted(events, key=lambda r: r[0]), WEIGHT // (len(DELAYS) ** len(edits))


def accept(method, event, now, known, last_scan, last_read, revision, left=1):
    """Signed payloads only. Chain extends the contract to later dates and cancellation."""
    if method in ("old", "clock", "agenda", "slowbase") or (
        method in ("retime", "late2", "slow") and left <= 1
    ):
        return False
    if not (last_scan < event.read <= now < event.read + 60) or event.read < last_read:
        return False
    if (
        event.new is not None
        and event.new <= now
        and not (method == "late2" and left >= 2 and now - event.new <= 2)
    ):
        return False
    if event.old is not None and event.old <= now:
        return False
    if method == "revision":
        return event.serial > revision
    if known is None or event.old != known:
        return False
    if method == "chain":
        return True
    return event.new is not None and event.new < known


def observe(edits, t):
    """Public future hint and a monotone version, only at a paid GET."""
    for e in reversed(edits):
        if e.read <= t:
            return (e.new if e.new is not None and e.new > t else None), e.serial
    return (OLD if OLD > t else None), 0


def trial(edits, arrivals, duration, budget, method, clock=OLD + 1, active=False):
    """Stop at first active GET, even when there is too little time left."""
    actual = edits[-1].new if edits else OLD
    known = OLD
    due = clock if method == "clock" else OLD + 1
    cadence = 900 if method in ("slow", "slowbase") else 300
    if method in PERIODIC and budget == 2:
        due = min(cadence, due)
    last_scan = last_read = serial = used = pos = 0
    reads = []
    activation = actual + 2 if active and actual is not None else None
    while used < budget:
        # Process all notices in receipt order, never consult a future correction.
        arrival, e = arrivals[pos] if pos < len(arrivals) else (None, None)
        if (
            activation is not None
            and (due is None or activation < due)
            and (arrival is None or activation < arrival)
        ):
            due = max(activation, last_scan + GAP)
            activation = None
            continue
        if arrival is not None and (due is None or arrival < due):
            pos += 1
            if not accept(
                method, e, arrival, known, last_scan, last_read, serial, budget - used
            ):
                continue
            last_read, serial = e.read, e.serial
            known = e.new
            if method in PERIODIC:
                due = min(due, max(known + 1, arrival))
            elif method == "audit":
                due = max(arrival, last_scan + GAP)
            elif method == "protected" and budget == 2 and used:
                due = OLD + 1
            else:
                due = None if known is None else known + 1
            if due is not None:
                due = max(due, last_scan + GAP)
            continue
        if due is None:
            break
        last_scan = due
        reads.append(due)
        used += 1
        if actual is not None and actual <= due < actual + duration:
            ready = int(due + RESERVE <= actual + duration)
            return (
                ready,
                used,
                1,
                int(ready and due - actual < 30),
                int(used > 1),
                0,
            ), reads
        # A failed GET returns the current hint. The protected comparison alone
        # holds the original slot even against a newly observed opening.
        known, serial = observe(edits, due)
        if method == "protected" and due < OLD + 1:
            target = OLD + 1
        elif known is not None:
            target = known + 1
        elif method in PERIODIC:
            target = due + cadence
        elif due < OLD + 1:
            target = OLD + 1
        else:
            target = None
        due = max(target, last_scan + GAP) if target is not None else None
    return (0, used, 0, 0, int(used > 1), used if actual is None else 0), reads


def fit_clock(budget, points=TRAIN, active=False):
    """Tune a single first GET without notices on different dates. Later hints are free with the GET."""
    cases = [(series(f, x), d) for f in FAMILIES for x in points for d in LENGTHS]

    def key(tick):
        totals = [0, 0, 0]
        for edits, dur in cases:
            r, _ = trial(edits, [], dur, budget, "clock", tick, active)
            totals[0] += r[0]
            totals[1] += r[3]
            totals[2] -= r[1]
        return (*totals, -tick)

    return max(range(GAP, 901), key=key)


def reference(method):
    if method in ("slow", "slowbase"):
        return "slowbase"
    return "agenda" if method in PERIODIC else "old"


def panel():
    records = []
    learned = {b: fit_clock(b) for b in (1, 2)}
    for b, clean, active in itertools.product((1, 2), (True, False), (False, True)):
        by_family = {f: {m: [0] * len(METRICS) for m in METHODS} for f in FAMILIES}
        by_width = {d: {m: [0] * len(METRICS) for m in METHODS} for d in LENGTHS}
        paired = {m: [0, 0] for m in METHODS}
        for f, x in itertools.product(FAMILIES, TEST):
            edits = series(f, x)
            mass = 0
            for arrivals, weight in arrangements(edits, clean):
                mass += weight
                for d in LENGTHS:
                    baselines = {}
                    for m in METHODS:
                        r, reads = trial(edits, arrivals, d, b, m, learned[b], active)
                        check(
                            len(reads) == r[1] <= b
                            and all(
                                y - x >= GAP for x, y in itertools.pairwise([0] + reads)
                            )
                        )
                        base = reference(m)
                        if m == base:
                            baselines[m] = r[0]
                        elif r[0] != baselines[base]:
                            paired[m][int(not r[0])] += weight
                        a, c = by_family[f][m], by_width[d][m]
                        for j, n in enumerate(r):
                            a[j] += weight * n
                            c[j] += weight * n
            check(mass == WEIGHT)
        records.append(
            {
                "budget": b,
                "clean": clean,
                "active": active,
                "clock": learned[b],
                "family": by_family,
                "width": {str(k): v for k, v in by_width.items()},
                "pairs": paired,
            }
        )
    return records


def archive(directory):
    snaps = []
    for name in ARCHIVES:
        days, _ = archival.read(directory / name)
        snaps.append(days[max(days)])
    out = Counter()
    first = set()
    branches = [{k[:2] for k in s.offers if k not in s.blocked} for s in snaps]
    for i, s in enumerate(snaps):
        for k, offer in s.offers.items():
            if k in s.blocked or offer.start <= s.day or (k, offer.start) in first:
                continue
            first.add((k, offer.start))
            later = [
                snap for j, snap in enumerate(snaps) if j > i and k[:2] in branches[j]
            ]
            if not any(r.day >= offer.start for r in later):
                continue
            out["schedules"] += 1
            out["before_old"] += int(any(r.day < offer.start for r in later))
            seen = [
                (r.day, r.offers[k].start)
                for r in later
                if k not in r.blocked and k in r.offers
            ]
            out["seen_before_old"] += int(any(t < offer.start for t, _ in seen))
            edits = [(t, d) for t, d in seen if d != offer.start]
            out["usable"] += int(any(t < min(offer.start, d) for t, d in edits))
            if edits:
                out["revised"] += 1
                when, new = edits[0]
                out["earlier"] += int(new < offer.start)
                out["first_seen_late"] += int(when > offer.start)
                out["backdated"] += int(new < s.day)
                out["returned"] += int(
                    any(t > when and d == offer.start for t, d in seen)
                )
    return {"sha256": {n: archival.SHA[n] for n in ARCHIVES}, "counts": out}


def total(row, m):
    return [sum(x) for x in zip(*(v[m] for v in row["family"].values()), strict=True)]


def fixed_ceiling():
    # A hindsight reference within the class of one fixed first time,
    # followed by a future hint or the original appointment when possible.
    out = []
    for b, active in itertools.product((1, 2), (False, True)):
        tick = fit_clock(b, TEST, active)
        values = [
            trial(series(f, x), [], d, b, "clock", tick, active)[0]
            for f, x, d in itertools.product(FAMILIES, TEST, LENGTHS)
        ]
        out.append([b, active, tick, *[sum(z) for z in zip(*values, strict=True)]])
    return out


def retained_threshold(overlap, activation):
    check(0 <= overlap <= 1 and 0 <= activation <= 1)
    return 1 / (1 + (1 - Fraction(overlap)) * (1 - Fraction(activation)))


def boundary(records, clean, method):
    """Signed improvement over the matching baseline as timely activation coverage rises."""
    gains = []
    for active in (False, True):
        r = next(
            x
            for x in records
            if (x["budget"], x["clean"], x["active"]) == (2, clean, active)
        )
        gains.append(total(r, method)[0] - total(r, reference(method))[0])
    check(gains[0] > 0 > gains[1])
    return str(Fraction(gains[0], gains[0] - gains[1]))


def derive(records):
    publication = Counter()
    for f, x in itertools.product(FAMILIES, TEST):
        for e in series(f, x):
            publication["all"] += len(LENGTHS)
            if e.old is not None and e.new is not None and e.new < e.old:
                publication["earlier"] += len(LENGTHS)
    return {
        "events": publication,
        "active_crossovers": [
            [clean, m, boundary(records, clean, m)]
            for clean in (False, True)
            for m in ("retime", "late2", "slow", "protected")
        ],
        "one_read_crossovers": [
            [str(f), str(a), str(retained_threshold(f, a))]
            for f in (Fraction(0), Fraction(1, 2), Fraction(9, 10), Fraction(1))
            for a in (Fraction(0), Fraction(1, 2), Fraction(1))
        ],
    }


def verify(report):
    check(report["weight"] == WEIGHT and report["metrics"] == list(METRICS))
    source = report["source"]
    check(source["sha256"] == {x: archival.SHA[x] for x in ARCHIVES})
    c = source["counts"]
    check(
        0 <= c["usable"] <= c["revised"] <= c["schedules"]
        and c["before_old"] >= c["seen_before_old"] >= c["usable"]
    )
    records = report["results"]
    check(report["derived"] == derive(records))
    check(
        len(records) == 8
        and {(r["budget"], r["clean"], r["active"]) for r in records}
        == set(itertools.product((1, 2), (True, False), (True, False)))
    )
    for r in records:
        check(
            set(r["family"]) == set(FAMILIES)
            and set(r["width"]) == set(map(str, LENGTHS))
        )
        for m in METHODS:
            z = total(r, m)
            check(
                z
                == [
                    sum(q)
                    for q in zip(*(v[m] for v in r["width"].values()), strict=True)
                ]
            )
            check(len(z) == len(METRICS))
            ready, used, opened, fast, second, canceled = z
            check(
                0 <= fast <= ready <= opened <= 352 * WEIGHT
                and opened <= used <= r["budget"] * 384 * WEIGHT
            )
            check(
                0 <= second <= 384 * WEIGHT * (r["budget"] - 1)
                and canceled <= 32 * WEIGHT * r["budget"]
            )
            check(r["family"]["cancel"][m][:3] == [0, canceled, 0])
            won, lost = r["pairs"][m]
            check(
                won - lost == ready - total(r, reference(m))[0]
                and won + lost <= 352 * WEIGHT
            )
        if r["budget"] == 1:
            check(total(r, "retime") == total(r, "agenda") == total(r, "late2"))
        if r["clean"]:
            check(total(r, "revision")[0] == 352 * WEIGHT)
        for method in ("old", "clock", "agenda", "slowbase"):
            other = next(
                q
                for q in records
                if q["budget"] == r["budget"]
                and q["active"] == r["active"]
                and q["clean"] != r["clean"]
            )
            check(total(r, method) == total(other, method))
    for b, active, tick, *z in report["best_fixed"]:
        check(GAP <= tick <= 900)
        check(
            all(
                z[0] * WEIGHT >= max(total(q, "clock")[0], total(q, "old")[0])
                for q in records
                if (q["budget"], q["active"]) == (b, active)
            )
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--rebuild", type=Path, metavar="CITY_CSV_FOLDER")
    g.add_argument("--replay", type=Path, metavar="CITY_CSV_FOLDER")
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args()
    data = {} if args.rebuild else json.loads(OUT.read_bytes())
    if args.rebuild or args.replay or args.simulate:
        rows = panel()
        directory = args.rebuild or args.replay
        source = archive(directory) if directory else data["source"]
        regenerated = {
            "source": source,
            "weight": WEIGHT,
            "metrics": list(METRICS),
            "results": rows,
            "best_fixed": fixed_ceiling(),
            "derived": derive(rows),
        }
        if args.rebuild:
            data = regenerated
        else:
            check(data == regenerated)
    verify(data)
    if args.rebuild:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(data["source"]["counts"], data["derived"], data["best_fixed"])
    for r in data["results"]:
        print(
            r["budget"],
            "clean" if r["clean"] else "mixed",
            "active" if r["active"] else "quiet",
            r["clock"],
        )
        for m in METHODS:
            print(m, *[x / WEIGHT for x in total(r, m) + r["pairs"][m]])


if __name__ == "__main__":
    main()
