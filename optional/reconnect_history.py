"""Replay time-correlated price publication gaps, with separate public and private counts."""

import argparse
import importlib.util
import json
from bisect import bisect_left, bisect_right
from pathlib import Path

from pao.core import require

from . import surprise_bands as bands
from .surprise_bands import DAY, DELAY, READ, RETRY
from .surprise_history import ARCHIVE, ROOT, intervals

SOURCES = {
    "2024-07": bands.SOURCES["2024-07"],
    "2024-08": (31, "75c90b06779b49bb8ff515fcf64593ec3326f4de758b493d083997ae9efe8a67"),
    "2024-09": (30, "817939ceafee2fc507c4e2448a7373d3619aaf6850d9ca451d4e477671620974"),
}
REPORT = ROOT / "results/reconnect-history.json"
HOUR = 3600
DURATIONS = (6 * HOUR, HOUR)
TARGETS = (5, 1)
POLICIES = ("normal", "silent", "retry", "defer", "replay", "current", "catalog")
FIELDS = ("extra", "quotes", "first", "quick", "day", "won", "lost")
CAUSES = ("day_end", "expired", "in_flight", "recoverable")


def archive(month, directory):
    """Keep the original studies' month list and archive path intact."""
    spec = importlib.util.spec_from_file_location("price_windows", bands.base.__file__)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.MONTHS.update(SOURCES)
    mod.ARCHIVE = directory
    return mod.read(month)


def send(w, limit, stamps, start, duration):
    """Times are source publication times. Equal private and public limits in this study."""
    back = start + duration
    left = bisect_left(stamps, start)
    right = bisect_left(stamps, back)
    missed = stamps[left:right]
    kept = stamps[:left] + stamps[right:]
    online = back < DAY
    low = online and w.prices[bisect_right(w.times, back) - 1] <= limit
    active = bool(missed) and low
    # Only a lost original can require a retry. Still charge all reissues.
    # A retry delayed to the exact recovery boundary is already available.
    reissue = {}
    for key, gap in (("retry", RETRY), ("defer", duration)):
        repeat = tuple(t + gap for t in missed if back <= t + gap < DAY)
        reissue[key] = (bisect_left(stamps, DAY - gap), kept + repeat)
    # Replayed prices arrive together and trigger at most one request for this item.
    return {
        "normal": (0, stamps),
        "silent": (0, kept),
        **reissue,
        "replay": (
            len(missed) if online else 0,
            kept + ((back,) if online and missed else ()),
        ),
        "current": (int(active), kept + ((back,) if active else ())),
        "catalog": (int(low), kept + ((back,) if low else ())),
    }


def check(w, limit, first, last, issued):
    """First authoritative qualifying response, including attempts already in flight."""
    quotes = 0
    unique = set(issued)
    for t in sorted(unique):
        begin = t + DELAY
        if begin >= DAY:
            break
        quotes += 1
        end = begin + READ
        if end < DAY and w.prices[bisect_right(w.times, end) - 1] <= limit:
            # Requests may overlap until the successful answer is known.
            quotes += sum(t < x < t + READ for x in unique)
            return quotes, int(end < last), int(end < min(last, first + 900)), 1
    return quotes, 0, 0, 0


def reason(start, duration, first, last):
    """Classify first signals inside the outage by remaining recovery time."""
    back = start + duration
    if not start <= first < back:
        return None
    if back == DAY:
        return "day_end"
    if last <= back:
        return "expired"
    if last <= back + DELAY + READ:
        return "in_flight"
    return "recoverable"


def blank():
    return {
        "lost_signals": 0,
        "first_at_risk": {k: 0 for k in CAUSES},
        "policies": {k: [0] * len(FIELDS) for k in POLICIES},
    }


def replay(panel, discount):
    phases = {
        (size, start): blank() for size in DURATIONS for start in range(0, DAY, size)
    }
    eligible = signals = 0
    for w in panel:
        limit, spans = intervals(w, discount)
        if not spans:
            # With equal limits this watch cannot emit or cause a private lookup.
            continue
        stamps = tuple(t for t, p in zip(w.times, w.prices, strict=True) if p <= limit)
        eligible += 1
        signals += len(stamps)
        first, last = spans[0]
        cache = {}
        for (size, start), row in phases.items():
            kind = reason(start, size, first, last)
            if kind:
                row["first_at_risk"][kind] += 1
            groups = send(w, limit, stamps, start, size)
            row["lost_signals"] += len(stamps) - len(groups["silent"][1])
            for _, issued in groups.values():
                if issued not in cache:
                    cache[issued] = check(w, limit, first, last, issued)
            reference = cache[groups["retry"][1]][1]
            for key, (extra, issued) in groups.items():
                quotes, hit, quick, day = cache[issued]
                scores = row["policies"][key]
                scores[0] += extra
                scores[1] += quotes
                scores[2] += hit
                scores[3] += quick
                scores[4] += day
                scores[5] += int(hit > reference)
                scores[6] += int(hit < reference)
    return {
        "signals": signals,
        "eligible": eligible,
        "durations": {
            str(size): [phases[size, start] for start in range(0, DAY, size)]
            for size in DURATIONS
        },
    }


def validate_phases(data, size, rows):
    n, signals = data["eligible"], data["signals"]
    require(len(rows) == DAY // size)
    require(sum(row["lost_signals"] for row in rows) == signals)
    require(sum(sum(row["first_at_risk"].values()) for row in rows) == n)
    # Across phases every first change falls in exactly one blackout.
    require(
        sum(r["policies"]["current"][2] for r in rows)
        == (len(rows) - 1) * rows[0]["policies"]["normal"][2]
        + sum(r["first_at_risk"]["recoverable"] for r in rows)
    )
    for i, row in enumerate(rows):
        p, cause, gap = row["policies"], row["first_at_risk"], row["lost_signals"]
        require(set(p) == set(POLICIES) and set(cause) == set(CAUSES))
        require(type(gap) is int and sum(cause.values()) <= gap <= signals)
        require(all(type(v) is int and v >= 0 for v in cause.values()))
        for key, scores in p.items():
            require(all(type(v) is int and v >= 0 for v in scores))
            extra, quotes, first, quick, day, won, lost = scores
            require(quick <= first <= day <= n and day <= quotes <= signals + extra)
            require(first == p["retry"][2] + won - lost)
            require(won <= first and lost <= n - first and extra <= signals)
            if key in ("normal", "silent"):
                require(extra == 0)
            if key in ("retry", "defer", "normal"):
                require(extra == rows[0]["policies"][key][0])
            if key in ("normal", "retry", "current", "replay", "catalog"):
                require(not lost)
            if key != "normal":
                require(p["silent"][2] <= first <= p["current"][2] <= p["normal"][2])
                require(p["silent"][3] <= quick <= p["current"][3] <= p["normal"][3])
        require(p["normal"][:5] == rows[0]["policies"]["normal"][:5])
        require(p["retry"][5:] == [0, 0])
        require(p["current"][0] <= p["replay"][0] <= gap)
        require(p["current"][0] <= p["catalog"][0])
        require(p["current"][2] <= p["silent"][2] + cause["recoverable"])
        require(p["current"][2:4] == p["replay"][2:4] == p["catalog"][2:4])
        if i == len(rows) - 1:
            require(sum(cause.values()) == cause["day_end"])
            require(all(p[k][1:5] == p["silent"][1:5] for k in POLICIES[2:]))
            require(p["replay"][0] == p["catalog"][0] == 0)
        else:
            require(not cause["day_end"] and p["replay"][0] == gap)


# Added after observing the hourly alignment of prices and outages in the first study.
PHASES = tuple(range(0, HOUR, 600))
SECONDARY = (
    "normal",
    "silent",
    "same",
    "current",
    "half",
    "half_first",
    "other",
    "other_first",
)
SENSITIVITY = ROOT / "results/reconnect-history-offsets.json"


def bounds(events, end, is_first):
    """Largest remaining outage length for a success, given that the first signal was lost.

    A qualifying source message at x is on time iff x + DELAY + READ < end.
    Remaining time d to reconnection is an integer in [1,HOUR]. Original messages
    survive at x >= first + d. The redundant path may return half an hour earlier.
    """
    first = events[0]
    cutoff = end - DELAY - READ - first - 1
    if cutoff < 0:
        return [0] * len(SECONDARY)
    latest = events[bisect_right(events, first + cutoff) - 1] - first
    index = bisect_right(events, first + cutoff - RETRY) - 1
    sent = events[index] + RETRY - first if index >= 0 else None
    base = min(HOUR, latest)

    def repeat(lead, only_first=False):
        if sent is None or only_first and not is_first:
            return base
        return min(HOUR, max(base, (RETRY if only_first else sent) + lead))

    return [
        HOUR,
        base,
        repeat(0),
        min(HOUR, cutoff),
        repeat(HOUR // 2),
        repeat(HOUR // 2, True),
        repeat(HOUR),
        repeat(HOUR, True),
    ]


def sensitivity(panel):
    public = extra_all = extra_first = 0
    out = {
        str(discount): {
            "eligible": 0,
            "first_signal_shared": 0,
            "measures": {
                key: {
                    offset: [0] * len(SECONDARY)
                    for offset in ("sum", *map(str, PHASES))
                }
                for key in ("first", "quick")
            },
        }
        for discount in (500, 750)
    }
    for w in panel:
        ids = bands.signals(w.prices)["deep"]
        if not ids:
            continue
        public += len(ids)
        extra_all += sum(w.times[i] + RETRY < DAY for i in ids)
        extra_first += int(w.times[ids[0]] + RETRY < DAY)
        for bps, row in out.items():
            limit = bands.cap(w.prices[0], int(bps))
            indices = tuple(i for i in ids if w.prices[i] <= limit)
            if not indices:
                continue
            row["eligible"] += 1
            shared = indices[0] == ids[0]
            row["first_signal_shared"] += int(shared)
            qualifying = tuple(w.times[i] for i in indices)
            first = qualifying[0]
            end = next(
                (
                    w.times[i]
                    for i in range(indices[0] + 1, len(w.times))
                    if w.prices[i] > limit
                ),
                DAY,
            )
            for key, cutoff in (("first", end), ("quick", min(end, first + 900))):
                scores = row["measures"][key]
                for j, maximum in enumerate(bounds(qualifying, cutoff, shared)):
                    scores["sum"][j] += maximum
                    for offset in PHASES:
                        remaining = HOUR - (first - offset) % HOUR
                        scores[str(offset)][j] += int(remaining <= maximum)
    return {
        "signals": public,
        "repeat": extra_all,
        "first_only": extra_first,
        "targets": out,
    }


def verify_sensitivity(data):
    require(data["columns"] == list(SECONDARY))
    primary = verify(json.loads(REPORT.read_bytes()))["months"]
    require(set(data["months"]) == set(SOURCES))
    for month, item in data["months"].items():
        base = primary[month]["discounts"]["5"]
        require(item["signals"] == base["signals"])
        require(item["repeat"] == base["durations"]["3600"][0]["policies"]["retry"][0])
        require(0 <= item["first_only"] <= item["repeat"])
        require(set(item["targets"]) == {"500", "750"})
        for target, rows in item["targets"].items():
            n = rows["eligible"]
            require(0 <= rows["first_signal_shared"] <= n <= base["eligible"])
            if target == "500":
                require(rows["first_signal_shared"] == n == base["eligible"])
            first, quick = (rows["measures"][k] for k in ("first", "quick"))
            require(set(first) == set(quick) == {"sum", *map(str, PHASES)})
            for offset, values in first.items():
                cap = n * (HOUR if offset == "sum" else 1)
                require(len(values) == len(quick[offset]) == len(SECONDARY))
                require(
                    all(
                        type(x) is int and type(y) is int and 0 <= y <= x <= cap
                        for x, y in zip(values, quick[offset], strict=True)
                    )
                )
                for col, vector in ((2, values), (3, quick[offset])):
                    clean, none, retry, current, half, small, alt, sparse = vector
                    require(none <= retry <= current <= clean)
                    require(none <= small <= half <= alt <= clean)
                    require(retry <= half and small <= sparse <= alt)
                    if target == "500":
                        require(alt == sparse)
                    if col == 3:
                        # No possible further first-15m checks beyond 284s.
                        require(alt == quick["0"][6] * (HOUR if offset == "sum" else 1))
                        if offset == "sum":
                            require(current <= n * (900 - DELAY - READ - 1))
                    require(
                        clean
                        == rows["measures"]["first" if col == 2 else "quick"]["0"][0]
                        * (HOUR if offset == "sum" else 1)
                    )
                    if target == "500" and offset == "0":
                        controls = base["durations"]["3600"]
                        for k, v in (
                            ("silent", none),
                            ("retry", retry),
                            ("current", current),
                        ):
                            total = sum(r["policies"][k][col] for r in controls)
                            require(total == 23 * clean + v)
    return data


def verify(data):
    require(data["columns"] == list(FIELDS) and set(data["months"]) == set(SOURCES))
    prior = json.loads(bands.REPORT.read_bytes())["2024-07"]
    for month, (days, sha) in SOURCES.items():
        m = data["months"][month]
        src = m["source"]
        require(src["sha256"] == sha and src["days"] == days)
        require(
            src["products"]
            == src["enrolled_products"] + src["no_open"] + src["conflict"]
        )
        require(0 < src["selected"] <= src["rows"])
        require(set(m["discounts"]) == set(map(str, TARGETS)))
        for target in TARGETS:
            d = m["discounts"][str(target)]
            require(
                0 <= d["eligible"] <= min(d["signals"], src["enrolled_products"] * days)
            )
            require(set(d["durations"]) == set(map(str, DURATIONS)))
            for size in DURATIONS:
                validate_phases(d, size, d["durations"][str(size)])
            if month == "2024-07":
                require(src == prior["source"])
                old = prior["targets_bps"][str(target * 100)]
                require(d["eligible"] == old["eligible"])
                key = "deep" if target == 5 else "inside"
                current = d["durations"]["21600"][0]["policies"]
                for name, loss, alias in (
                    ("normal", "ok", key),
                    ("silent", "blackout", key),
                    ("retry", "blackout", key + "_repeat"),
                ):
                    v = old["policies"][loss][alias]
                    require(v[0] == d["signals"])
                    require(current[name][:5] == [v[j] for j in (1, 9, 6, 7, 8)])
    return data


def measure(directory, secondary):
    data = {"columns": list(SECONDARY if secondary else FIELDS), "months": {}}
    for m in SOURCES:
        src, days = archive(m, directory)
        print(m, src, flush=True)
        panel = [w for day in days for w in day]
        if secondary:
            data["months"][m] = sensitivity(panel)
            continue
        scores = {}
        for target in TARGETS:
            scores[str(target)] = replay(panel, target)
            print(m, target, scores[str(target)]["eligible"], flush=True)
        data["months"][m] = {"source": src, "discounts": scores}
    return verify_sensitivity(data) if secondary else verify(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument(
        "--offsets", action="store_true", help="secondary hourly alignment study"
    )
    args = parser.parse_args()
    path = SENSITIVITY if args.offsets else REPORT
    validator = verify_sensitivity if args.offsets else verify
    if args.measure:
        report = measure(args.archive, args.offsets)
        if path.exists():
            require(report == json.loads(path.read_bytes()))
        else:
            with path.open("x") as f:
                json.dump(report, f, sort_keys=True, separators=(",", ":"))
                f.write("\n")
    validator(json.loads(path.read_bytes()))
    print("Verified", path.name)
