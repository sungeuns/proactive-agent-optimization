"""Four cart reads, two allowed entries, a public revision clock and actual interruptions."""

import argparse
import hashlib
import json
from bisect import bisect_left, bisect_right
from collections import Counter
from datetime import date
from typing import NamedTuple
from xml.etree import ElementTree
from zipfile import ZipFile

from optional import station_history as history

OUT = history.REPORT.with_name("bell-history.json")
DAY = 86400
END = 28 * DAY
PRIVATE = 15
STARTS = tuple(
    (date(2025, m, d) - history.ORIGIN).days * DAY
    for m, d in ((2, 3), (5, 5), (8, 4), (12, 1))
)
PERIODS = tuple(range(6, 217, 6))
FAULTS = (
    "clean",
    "instant",
    "day",
    "three_days",
    "loss10",
    "loss50",
    "loss90",
    "week",
    "jitter",
)
METHODS = ("every", "material", "total", "refresh", "free", "edge", "adaptive")
KEYS = (
    "first",
    "both",
    "two",
    "quick",
    "alerts",
    "carts",
    "failed",
    "same",
    "early",
    "outside",
    "reads",
)
PHASES = ("may", "august", "december")


def require(ok):
    if not ok:
        raise ValueError("Inconsistent notification evidence")


class Signal(NamedTuple):
    time: int
    amount: int
    changed: bool
    draw: int


class Window(NamedTuple):
    times: tuple
    amounts: tuple
    pulses: tuple


def build(stamps, times, amounts, start, seed):
    a, b = bisect_right(times, start), bisect_left(times, start + END)
    if not a or not amounts[a - 1]:
        return None
    if bisect_right(stamps, start) == bisect_left(stamps, start - 7 * DAY):
        return None
    selected = (0, *(t - start for t in times[a:b]))
    prices = tuple(amounts[a - 1 : b])
    updates = stamps[bisect_right(stamps, start) : bisect_left(stamps, start + END)]
    changes = set(times[a:b])
    pulses = []
    for t in sorted(changes.union(updates)):
        p = amounts[bisect_right(times, t) - 1]
        key = f"bell-v1/{seed}/{t}".encode()
        draw = int.from_bytes(hashlib.sha256(key).digest()[:8], "big") % 100
        pulses.append(Signal(t - start, p, t in changes, draw))
    return Window(selected, prices, tuple(pulses))


def windows(station, fuel):
    """Collapse identical timestamps, keeping later identical-price reports as revisions."""
    quotes = {}
    for p in station.findall(f'./prix[@id="{fuel}"]'):
        t = history.instant(p.attrib["maj"])
        amount = history.amount(p.attrib["valeur"])
        if quotes.setdefault(t, amount) != amount:
            return "conflict", []
    if not quotes:
        return "absent", []
    unavailable = Counter()
    for row in station.findall(f'./rupture[@id="{fuel}"]') + station.findall(
        "fermeture"
    ):
        if not row.attrib:
            continue
        start = history.instant(row.attrib["debut"])
        unavailable[start] += 1
        if row.get("fin"):
            end = history.instant(row.attrib["fin"])
            if end <= start:
                return "invalid", []
            unavailable[end] -= 1
    prior = closed = 0
    times = []
    prices = []
    for t in sorted(set(quotes) | set(unavailable)):
        prior = quotes.get(t, prior)
        closed += unavailable[t]
        amount = 0 if closed else prior
        if not prices or amount != prices[-1]:
            times.append(t)
            prices.append(amount)
    stamps = sorted(quotes)
    source = station.attrib["id"] + "/" + fuel
    return "included", [build(stamps, times, prices, s, source) for s in STARTS]


def load(path):
    require(hashlib.sha256(path.read_bytes()).hexdigest() == history.DIGEST)
    panels = {k: [[] for _ in STARTS] for k in ("diesel", "e10")}
    counts = Counter()
    with (
        ZipFile(path) as archive,
        archive.open("PrixCarburants_annuel_2025.xml") as xml,
    ):
        for _, station in ElementTree.iterparse(xml):
            if station.tag != "pdv":
                continue
            counts["stations"] += 1
            if station.find('./horaires[@automate-24-24="1"]') is not None:
                counts["automatic"] += 1
                for name, code in (("diesel", "1"), ("e10", "5")):
                    status, rows = windows(station, code)
                    counts[name + "_" + status] += 1
                    for i, w in enumerate(rows):
                        if w is not None:
                            panels[name][i].append(w)
            station.clear()
    return dict(counts), panels


def episodes(w, cap):
    starts = []
    marks = []
    inside = False
    for t, p in zip(w.times, w.amounts, strict=True):
        if p:
            if not inside and p <= cap:
                starts.append(t)
            inside = p <= cap
        marks.append(len(starts) if p and inside else 0)
    return starts, marks


def delivered(w, fault):
    require(fault in FAULTS)
    loss = int(fault[4:]) if fault.startswith("loss") else 0
    result = []
    for s in w.pulses:
        if s.draw < loss or fault == "week" and s.time < 7 * DAY:
            continue
        lag = {"instant": 0, "day": DAY, "three_days": 3 * DAY}.get(fault, 600)
        if fault == "jitter" and s.draw < 20:
            lag = 2 * DAY
        if s.time + lag < END:
            result.append((s.time + lag, s.time, s.amount, s.changed))
    return sorted(result)


def fixed(hours):
    return tuple(
        (i * hours * 3600, 0, 0, True) for i in (1, 2, 3) if i * hours * 3600 < END
    )


def replay(w, cap, truth, tape, method):
    """Decide on delivered information only. Labels below are for scoring."""
    starts, marks = truth
    inside = False
    used = 1
    hits = []
    ready = 0
    same = failed = reads = early = 0
    quick = False
    last_version = 0
    prior_public = False
    for at, version, public, material in tape:
        if used >= 4 and method != "free" or len(hits) == 2:
            break
        if at < ready or method == "material" and not material:
            continue
        if method == "edge":
            if not public or (public <= cap) == prior_public:
                continue
            prior_public = public <= cap
        if method == "adaptive":
            if version <= last_version:
                continue
            last_version = version
        if method == "refresh" or method == "adaptive" and at - version > 3600:
            reads += 1
            public = w.amounts[bisect_right(w.times, at) - 1]
        if method in ("total", "refresh", "adaptive") and (
            not public or (public <= cap) == inside
        ):
            continue
        used += 1
        ready = at + PRIVATE
        if used == 4 and starts and at < starts[0]:
            early = 1
        i = bisect_right(w.times, at) - 1
        price = w.amounts[i]
        if (
            not price
            or ready >= END
            or i + 1 < len(w.times)
            and w.times[i + 1] <= ready
        ):
            failed += 1
            continue
        now = price <= cap
        if now == inside:
            same += 1
        elif now:
            hits.append(marks[i])
            if marks[i] == 1 and ready - starts[0] < 900:
                quick = True
        inside = now
    return (
        int(1 in hits),
        int(hits == [1, 2]),
        int(len(hits) == 2),
        int(quick),
        len(hits),
        used,
        failed,
        same,
        early,
        used - 1 if not starts else 0,
        reads,
    )


def train(group, cut):
    records = []
    for hours in PERIODS:
        tape = fixed(hours)
        both = first = 0
        for w in group:
            cap = w.amounts[0] - cut
            outcome = replay(w, cap, episodes(w, cap), tape, "fixed")
            first += outcome[0]
            both += outcome[1]
        records.append([hours, both, first])
    best = max(records, key=lambda x: (x[1], x[2], -x[0]))[0]
    one = max(records, key=lambda x: (x[2], x[1], -x[0]))[0]
    return {"watches": len(group), "hours": best, "first_hours": one, "scores": records}


def sum_into(row, values):
    for k, v in enumerate(values):
        row[k] += v


def group_score(group, cut, hours, faults, first_hours):
    stats = Counter(watches=len(group))
    clocks = {k: [0] * len(KEYS) for k in ("weekly", "fixed", "first_clock")}
    tests = {
        fault: {
            "packets": 0,
            "methods": {k: [0] * len(KEYS) for k in METHODS},
            "pairs": {
                k: [0] * 4
                for k in (
                    "every",
                    "material",
                    "refresh",
                    "fixed",
                    "weekly",
                    "free",
                    "edge",
                    "adaptive",
                    "first_clock",
                )
            },
        }
        for fault in faults
    }
    schedules = {
        "weekly": fixed(168),
        "fixed": fixed(hours),
        "first_clock": fixed(first_hours),
    }
    for w in group:
        cap = w.amounts[0] - cut
        truth = episodes(w, cap)
        starts = truth[0]
        stats["first"] += int(bool(starts))
        stats["both"] += int(len(starts) >= 2)
        stats["emitted"] += len(w.pulses)
        stats["material"] += len(w.times) - 1
        stats["overload"] += int(len(w.pulses) > 3)
        stats["closures"] += int(0 in w.amounts)
        scheduled = {}
        for key, tape in schedules.items():
            scheduled[key] = replay(w, cap, truth, tape, "fixed")
            sum_into(clocks[key], scheduled[key])
        for fault, test in tests.items():
            tape = delivered(w, fault)
            test["packets"] += len(tape)
            outcomes = scheduled.copy()
            for method in METHODS:
                obs = replay(w, cap, truth, tape, method)
                outcomes[method] = obs
                sum_into(test["methods"][method], obs)
            total = outcomes["total"]
            for key, pair in test["pairs"].items():
                comp = outcomes[key]
                sum_into(
                    pair,
                    (
                        total[0] > comp[0],
                        total[0] < comp[0],
                        total[1] > comp[1],
                        total[1] < comp[1],
                    ),
                )
    return {"counts": dict(stats), "clocks": clocks, "faults": tests}


def run(path=history.ARCHIVE):
    counts, panels = load(path)
    data = {
        "sha256": history.DIGEST,
        "archive": counts,
        "fields": list(KEYS),
        "panels": {},
    }
    for name, cut in (("diesel", 20), ("e10", 20), ("diesel", 10), ("diesel", 40)):
        tuning, *later = panels[name]
        schedule = train(tuning, cut)
        faults = FAULTS if cut == 20 else ("clean", "loss50", "day")
        blocks = {}
        for label, group in zip(PHASES, later, strict=True):
            blocks[label] = group_score(
                group, cut, schedule["hours"], faults, schedule["first_hours"]
            )
            print(name, cut, label, blocks[label]["counts"], flush=True)
        data["panels"][name + str(cut)] = {"training": schedule, "evaluation": blocks}
    return data


def aggregate(panel, fault):
    blocks = panel["evaluation"].values()
    counts = Counter()
    rows = {k: Counter() for k in (*METHODS, "weekly", "fixed", "first_clock")}
    pairs = {k: Counter() for k in rows if k != "total"}
    for block in blocks:
        record = block["faults"][fault]
        counts.update(block["counts"])
        counts["delivered"] += record["packets"]
        for key, values in (block["clocks"] | record["methods"]).items():
            rows[key].update(dict(zip(KEYS, values, strict=True)))
        for key, values in record["pairs"].items():
            pairs[key].update(
                dict(
                    zip(
                        ("first_add", "first_loss", "both_add", "both_loss"),
                        values,
                        strict=True,
                    )
                )
            )
    return counts, rows, pairs


def natural(values):
    require(all(type(v) is int and v >= 0 for v in values))


def verify_score(values, counts, method, packets):
    require(len(values) == len(KEYS))
    natural(values)
    row = dict(zip(KEYS, values, strict=True))
    n = counts["watches"]
    require(row["quick"] <= row["first"] <= counts["first"])
    require(row["both"] <= row["first"])
    require(row["both"] <= row["two"] <= counts["both"])
    require(row["first"] + row["two"] <= row["alerts"] <= counts["first"] + row["two"])
    require(n <= row["carts"] <= n + packets)
    if method != "free":
        require(row["carts"] <= 4 * n)
    if method not in METHODS:
        require(row["carts"] == 4 * n)
    if method not in ("refresh", "adaptive"):
        require(row["reads"] == 0)
    require(row["reads"] <= packets)
    require(row["outside"] <= row["carts"] - n)
    require(row["early"] <= counts["first"])
    exits = row["carts"] - n - row["failed"] - row["same"] - row["alerts"]
    require(row["two"] <= exits <= row["alerts"] - row["two"])
    if method != "free":
        require(row["early"] + row["first"] <= counts["first"])
        require(row["two"] * 3 <= row["carts"] - n - row["failed"] - row["same"])
    return row


def verify(report):
    require(report["sha256"] == history.DIGEST and report["fields"] == list(KEYS))
    archive = report["archive"]
    natural(archive.values())
    require(archive["stations"] == 14420 and archive["automatic"] == 5958)
    for fuel in ("diesel", "e10"):
        require(
            sum(n for key, n in archive.items() if key.startswith(fuel + "_"))
            == archive["automatic"]
        )
    require(set(report["panels"]) == {"diesel10", "diesel20", "diesel40", "e1020"})
    for label, panel in report["panels"].items():
        training = panel["training"]
        scores = training["scores"]
        require([row[0] for row in scores] == list(PERIODS))
        require(all(0 <= two <= one <= training["watches"] for _, two, one in scores))
        require(
            training["hours"]
            == max(scores, key=lambda row: (row[1], row[2], -row[0]))[0]
        )
        require(
            training["first_hours"]
            == max(scores, key=lambda row: (row[2], row[1], -row[0]))[0]
        )
        require(set(panel["evaluation"]) == set(PHASES))
        for group in panel["evaluation"].values():
            counts = group["counts"]
            natural(counts.values())
            require(counts["both"] <= counts["first"] <= counts["watches"])
            require(counts["material"] <= counts["emitted"])
            require(set(group["clocks"]) == {"weekly", "fixed", "first_clock"})
            faults = group["faults"]
            require(
                set(faults)
                == set(FAULTS if label.endswith("20") else ("clean", "loss50", "day"))
            )
            require(faults["loss50"]["packets"] <= faults["clean"]["packets"])
            if "instant" in faults:
                require(faults["instant"]["packets"] == counts["emitted"])
                require(
                    faults["loss90"]["packets"]
                    <= faults["loss50"]["packets"]
                    <= faults["loss10"]["packets"]
                )
            for fault, trial in faults.items():
                packets = trial["packets"]
                require(0 <= packets <= counts["emitted"])
                require(set(trial["methods"]) == set(METHODS))
                rows = {
                    k: verify_score(
                        v, counts, k, packets if k in METHODS else 3 * counts["watches"]
                    )
                    for k, v in (trial["methods"] | group["clocks"]).items()
                }
                require(set(trial["pairs"]) == set(rows) - {"total"})
                for name, values in trial["pairs"].items():
                    natural(values)
                    for index, metric in ((0, "first"), (2, "both")):
                        won, lost = values[index : index + 2]
                        require(
                            won <= rows["total"][metric] and lost <= rows[name][metric]
                        )
                        require(
                            rows["total"][metric] + lost
                            == rows[name][metric] + won
                            <= counts[metric]
                        )
                if fault in ("clean", "instant", "week", "loss50", "loss10", "loss90"):
                    require(rows["adaptive"] == rows["total"])
                if fault == "instant":
                    require(rows["refresh"]["carts"] == rows["total"]["carts"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Compare with the pinned local annual archive",
    )
    args = parser.parse_args()
    report = json.loads(OUT.read_bytes())
    verify(report)
    if args.replay:
        require(run() == report)
    for label, panel in report["panels"].items():
        counts, rows, _ = aggregate(panel, "clean")
        print(
            label,
            "available",
            counts["both"],
            "both, carts",
            {k: (r["both"], r["carts"]) for k, r in rows.items()},
        )


if __name__ == "__main__":
    main()
