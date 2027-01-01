"""Two visits per synthetic watch list over pinned public Mexican price changes."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import UTC, datetime
from itertools import combinations
from pathlib import Path

from . import resend_history as mx

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/catch-gap-trace.json"
PLAN = ROOT / "research/catch-gap-trace-plan.ko.md"
PIN = "7c1553b7cccbcc5112db74508dee447b9041f46773d149e2eb61a4beae164400"
START = int(datetime(2026, 11, 10, tzinfo=UTC).timestamp())
PEAK = int(datetime(2026, 12, 17, tzinfo=UTC).timestamp())
STEP = 8 * 3600
WIDTH = 8 * STEP
GROUPS = 2048
LEVELS = ("none", "quarter", "half", "full", "wave")
PAIRS = tuple(combinations(range(8), 2))
REGULAR = tuple((i, i + 4) for i in range(4))


def need(ok):
    if not ok:
        raise ValueError("Unexpected surprise disclosure data")


def sources():
    need(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PIN)
    return {
        "plan": PIN,
        "code": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "reader": hashlib.sha256(Path(mx.__file__).read_bytes()).hexdigest(),
        "data": mx.STEAM,
    }


def tie(pair):
    a, b = pair
    gaps = (a, b - a - 1, 7 - b)
    return max(gaps), sum(g * g for g in gaps), pair


RANKED = tuple(sorted(PAIRS, key=tie))
CAP3 = tuple(pair for pair in RANKED if tie(pair)[0] <= 3)
CAP2 = tuple(pair for pair in RANKED if tie(pair)[0] <= 2)
SHORT = ((),) + tuple((i,) for i in range(8)) + PAIRS


def bucket(label, value):
    raw = f"OfferWatch-gap-241/{label}/{value}".encode()
    return int.from_bytes(hashlib.sha256(raw).digest(), "big")


def intervals(rows):
    """The first row only establishes registration state. A reversal closes a window."""
    prior = False
    start = None
    for i, (when, q, r) in enumerate(rows):
        eligible = 0 < 5 * q <= 4 * r
        if i and eligible and not prior:
            start = when
        if not eligible and start is not None:
            yield start, min(start + 2 * STEP, when)
            start = None
        prior = eligible
    if start is not None:
        yield start, start + 2 * STEP


def event(origin, start, stop, flags):
    need(origin < start <= origin + WIDTH and start < stop <= start + 2 * STEP)
    first = (start - origin - 1) // STEP
    tick = origin + (first + 1) * STEP
    opening = (1 << first) if tick < stop else 0
    later = (2 << first) if first < 7 and tick + STEP < stop else 0
    return (opening | later, opening, flags, not (PEAK <= start < PEAK + 3 * STEP))


def book(table):
    registered = defaultdict(list)
    active = []
    waves = {}
    for app, rows in table.items():
        g = bucket("watch", app) % GROUPS
        anchor = rows[0][0]
        registered[g].append(anchor)
        public = bucket("app", app) % 4
        state = 8 | (2 if public == 0 else 0) | (4 if public < 2 else 0)
        entries = []
        for t, end in intervals(rows):
            if t not in waves:
                waves[t] = 16 if bucket("wave", t) % 2 else 0
            entries.append((t, end, state | waves[t]))
        if entries:
            active.append((g, anchor, entries))
    return {g: sorted(ts) for g, ts in registered.items()}, active


def partition(active, base, count):
    windows = defaultdict(list)
    for g, anchor, entries in active:
        last = None
        for t, end, flags in entries:
            i = (t - base - 1) // WIDTH
            if not 0 <= i < count or last == i:
                continue
            origin = base + i * WIDTH
            if anchor > origin:
                continue
            last = i
            windows[i, g].append(event(origin, t, end, flags))
    return windows


def sets(events):
    seen, opening, disclosures, offpeak = [0] * 8, [0] * 8, [0] * len(LEVELS), 0
    for j, (mask, first, flag, quiet) in enumerate(events):
        mark = 1 << j
        if quiet:
            offpeak |= mark
        if first:
            opening[first.bit_length() - 1] |= mark
        while mask:
            k = mask.bit_length() - 1
            seen[k] |= mark
            mask ^= 1 << k
        for k in range(len(LEVELS)):
            if flag & (1 << k):
                disclosures[k] |= mark
    return seen, opening, disclosures, offpeak


def unions(masks):
    return {
        (): 0,
        **{(j,): m for j, m in enumerate(masks)},
        **{p: masks[p[0]] | masks[p[1]] for p in PAIRS},
    }


def policies(full, opening, known, previous):
    wins = {p: (covered & known).bit_count() for p, covered in full.items()}
    only = max(SHORT, key=wins.get)
    return {
        "only": only,
        "keep": next(p for p in RANKED if all(i in p for i in only)),
        "early": max(RANKED, key=lambda p: (wins[p], (opening[p] & known).bit_count())),
        "fill": max(RANKED, key=wins.get),
        "gap3": max(CAP3, key=wins.get),
        "gap2": CAP2[0],
        "prior": previous,
        "oracle": max(RANKED, key=lambda p: full[p].bit_count()),
        **{f"fixed{i}": p for i, p in enumerate(REGULAR)},
    }


def calendar(registered, active, base, count, levels=LEVELS):
    windows = partition(active, base, count)
    index = {name: LEVELS.index(name) for name in levels}
    totals = {level: Counter() for level in levels}
    metrics = {level: defaultdict(Counter) for level in levels}
    histories = {}
    visits = watchers = empty = 0
    for i in range(count):
        origin = base + i * WIDTH
        for g, anchors in registered.items():
            n = bisect_right(anchors, origin)
            if not n:
                continue
            watchers += n
            visits += 1
            previous = histories.get(g, REGULAR[2])
            events = windows.get((i, g))
            if not events:
                empty += 1
                histories[g] = CAP2[0]
                continue
            masks, starts, published, other = sets(events)
            full = unions(masks)
            opening = unions(starts)
            histories[g] = max(RANKED, key=lambda p: full[p].bit_count())
            for level, k in index.items():
                known = published[k]
                counts = totals[level]
                counts.update(
                    items=len(events),
                    known=known.bit_count(),
                    offpeak=other.bit_count(),
                    other_unknown=(other & ~known).bit_count(),
                    unreachable=sum(1 for e in events if not e[0]),
                )
                strategies = policies(full, opening, known, previous)
                ref = full[REGULAR[2]]
                for method, pair in strategies.items():
                    hit = full[pair]
                    metrics[level][method].update(
                        visits=len(pair),
                        hits=hit.bit_count(),
                        unknown=(hit & ~known).bit_count(),
                        opening=opening[pair].bit_count(),
                        offpeak=(hit & other).bit_count(),
                        other_unknown=(hit & other & ~known).bit_count(),
                        gained=(hit & ~ref).bit_count(),
                        lost=(ref & ~hit).bit_count(),
                    )
    for table in metrics.values():
        for method, m in table.items():
            if method != "only":
                m["visits"] += 2 * empty
    return {
        "start": base,
        "blocks": count,
        "schedules": visits,
        "app_blocks": watchers,
        "empty": empty,
        "totals": totals,
        "methods": metrics,
    }


def measure():
    table, counts = mx.read_steam(ROOT / "artifacts/catch-ledger-sources-mx.zip")
    registered, active = book(table)
    frames = {}
    for phase in range(8):
        start = START + phase * STEP
        count = (max(counts) - start) // WIDTH
        frames[str(phase)] = calendar(
            registered, active, start, count, LEVELS if not phase else ("half",)
        )
    return json.loads(
        json.dumps(
            {
                "sources": sources(),
                "apps": len(table),
                "records": sum(counts.values()),
                "timestamps": len(counts),
                "last": max(counts),
                "frames": frames,
            }
        )
    )


def verify(doc):
    need(
        doc["sources"] == sources()
        and (doc["apps"], doc["timestamps"], doc["records"]) == (184836, 141, 418939)
    )
    need(set(doc["frames"]) == set(map(str, range(8))))
    for name, frame in doc["frames"].items():
        levels = LEVELS if name == "0" else ("half",)
        start = START + int(name) * STEP
        need(
            frame["start"] == start
            and frame["blocks"] == (doc["last"] - start) // WIDTH
        )
        need(
            0 < frame["empty"] < frame["schedules"] <= GROUPS * frame["blocks"]
            and frame["schedules"]
            <= frame["app_blocks"]
            <= doc["apps"] * frame["blocks"]
        )
        need(set(frame["totals"]) == set(frame["methods"]) == set(levels))
        half = frame["totals"]["half"]
        for level in levels:
            d = frame["totals"][level]
            p = frame["methods"][level]
            need(
                set(d) == {"items", "known", "offpeak", "other_unknown", "unreachable"}
                and all(type(v) is int and v >= 0 for v in d.values())
            )
            need(
                0 <= d["known"] <= d["items"]
                and d["other_unknown"] <= d["offpeak"] <= d["items"]
            )
            need(
                set(p)
                == {
                    "only",
                    "keep",
                    "early",
                    "fill",
                    "gap3",
                    "gap2",
                    "prior",
                    "oracle",
                    "fixed0",
                    "fixed1",
                    "fixed2",
                    "fixed3",
                }
            )
            need(all(half[f] == d[f] for f in ("items", "offpeak", "unreachable")))
            for key, r in p.items():
                need(
                    set(r)
                    == {
                        "visits",
                        "hits",
                        "unknown",
                        "opening",
                        "offpeak",
                        "other_unknown",
                        "gained",
                        "lost",
                    }
                )
                need(all(type(v) is int and v >= 0 for v in r.values()))
                need(
                    r["visits"] <= frame["schedules"] * 2
                    if key == "only"
                    else r["visits"] == frame["schedules"] * 2
                )
                need(
                    r["other_unknown"] <= r["offpeak"] <= d["offpeak"]
                    and r["other_unknown"] <= min(d["other_unknown"], r["unknown"])
                )
                need(
                    r["unknown"] <= min(r["hits"], d["items"] - d["known"])
                    and r["hits"] - r["unknown"] <= d["known"]
                )
                need(
                    r["opening"]
                    <= r["hits"]
                    <= p["oracle"]["hits"]
                    <= d["items"] - d["unreachable"]
                )
                need(r["hits"] + r["lost"] == p["fixed2"]["hits"] + r["gained"])
                if key not in ("only", "fill", "gap3", "keep", "early"):
                    need(
                        all(
                            v == frame["methods"]["half"][key][k]
                            for k, v in r.items()
                            if k not in ("unknown", "other_unknown")
                        )
                    )

            def hits(x, p=p):
                return p[x]["hits"] - p[x]["unknown"]

            need(
                hits("fill")
                == hits("early")
                == hits("keep")
                == hits("only")
                >= hits("gap3")
                >= hits("gap2")
            )
            need(
                all(
                    p["keep"][k] >= p["only"][k]
                    for k in ("hits", "unknown", "opening", "offpeak", "other_unknown")
                )
            )
            if level == "none":
                need(
                    d["known"] == p["only"]["hits"] == p["only"]["visits"] == 0
                    and p["fill"] == p["gap3"] == p["gap2"]
                )
            if level == "full":
                need(d["items"] == d["known"] and p["fill"] == p["oracle"])
    return doc


def main():
    parser = argparse.ArgumentParser()
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--measure", action="store_true")
    flags.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.measure or args.replay:
        fresh = verify(measure())
        if args.measure:
            with FILE.open("x", encoding="utf8") as f:
                print(json.dumps(fresh, sort_keys=True, separators=(",", ":")), file=f)
        else:
            need(fresh == json.loads(FILE.read_bytes()))
    doc = verify(json.loads(FILE.read_bytes()))
    f = doc["frames"]["0"]
    for name, cell in f["methods"].items():
        print(name, f["totals"][name], {m: v["hits"] for m, v in cell.items()})


if __name__ == "__main__":
    main()
