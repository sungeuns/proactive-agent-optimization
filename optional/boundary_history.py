"""Storewide clock sensitivity on 27 frozen price scans. No network access."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import datetime

from . import store_prices as archive

REPORT = archive.ROOT / "results/boundary-history.json"
MANIFEST_HASH = "847c94f35a360eb114d88e0c65274bae35cebc44b3cd06b8a8acfcaf3eb7dfd8"
WIDTHS = (1, 20, 100, 0)  # 0 means the entire outstanding regional catalog.
CUTS = (10, 20, 50)
PERIODS = (6, 12, 24, 48, 96, 168)
PHASES = ("early", "first", "later", "after")
NEXT = ("eligible", "above", "unknown", "no_read")


def seconds(stamp):
    return int(datetime.fromisoformat(stamp).timestamp())


def windows(name, files):
    """Use scan intervals, never an imputed within-scan product timestamp."""
    begin, end = map(seconds, archive.EVENTS[name])
    times = [(seconds(f["start"]), seconds(f["end"])) for f in files]
    if len(times) != 9 or not times[3][1] < begin <= times[4][0]:
        raise ValueError("Missing pre/post scans")
    tail = "later" if times[8][1] < end else "after"
    phases = ["early"] * 3 + ["first"] + ["later"] * 3 + [tail]
    return times, (begin, end), phases


def checks(times, boundaries=(), hours=None, *, delay=False, hour=None):
    """After reading an available scan, set the next deadline using current knowledge."""
    chosen = []
    next_due = 0
    for i, (start, finish) in enumerate(times):
        if start < next_due:
            continue
        chosen.append(i)
        due = []
        if hour is not None:
            tick = finish // 86400 * 86400 + hour * 3600
            due.append(tick if tick > finish else tick + 86400)
        if hours is not None:
            due.append(finish + hours * 3600)
        if not delay or len(chosen) >= 2:
            due.extend(t for t in boundaries if t > finish)
        if not due:
            break
        next_due = min(due)
    return chosen


def policies(times, boundaries):
    choices = {"all": list(range(len(times))), "calendar": checks(times, boundaries)}
    for hours in PERIODS:
        choices[f"fixed{hours}"] = checks(times, hours=hours)
        choices[f"cap{hours}"] = checks(times, boundaries, hours)
    choices["delayed24"] = checks(times, boundaries, 24, delay=True)
    choices["union24"] = sorted(set(choices["calendar"]) | set(choices["fixed24"]))
    for h in range(24):
        choices[f"utc{h}"] = checks(times, hour=h)
    return choices


def opportunities(scans, cut):
    """Summarize observed paths. These outcome labels never choose read times."""
    patterns = Counter()
    missing = [0] * (len(scans) - 1)
    gaps = 0
    any_gap = 0
    for key, base in scans[0].items():
        flags = unknown = 0
        prior_known = True
        for j, scan in enumerate(scans[1:], 1):
            p = scan.get(key)
            if p is None:
                missing[j - 1] += 1
                unknown |= 1 << j
            elif archive.qualifies(base, p, cut):
                if not flags:
                    gaps += int(not prior_known)
                    any_gap += int(bool(unknown))
                flags |= 1 << j
            prior_known = p is not None
        patterns[key % len(archive.MARKETS), flags, unknown] += 1
    return patterns, {"missing": missing, "preceded_by_gap": gaps, "prior_gap": any_gap}


def mask(chosen):
    return sum(1 << i for i in chosen)


def cost(pending, width):
    return sum((n + width - 1) // width if width else int(n > 0) for n in pending)


def score(chosen, patterns):
    """Charge page reads before retiring any matches on that scan."""
    attempted = mask(chosen)
    pending = [0] * len(archive.MARKETS)
    done = [[0] * len(pending) for _ in range(max(chosen) + 1)]
    missed = on_time = late = 0
    next_read = dict.fromkeys(NEXT, 0)
    for (market, flags, unknown), count in patterns.items():
        pending[market] += count
        if not flags:
            continue
        first = flags & -flags
        if not first & attempted:
            later = attempted & ~(first - 1)
            probe = later & -later
            if not probe:
                state = "no_read"
            elif probe & flags:
                state = "eligible"
            elif probe & unknown:
                state = "unknown"
            else:
                state = "above"
            next_read[state] += count
        seen = flags & attempted
        if not seen:
            missed += count
            continue
        found = seen & -seen
        done[found.bit_length() - 1][market] += count
        if found == first:
            on_time += count
        else:
            late += count
    requests = {str(width): 0 for width in WIDTHS}
    for i in chosen:
        for width in WIDTHS:
            requests[str(width)] += cost(pending, width)
        pending = [a - b for a, b in zip(pending, done[i], strict=True)]
    return {
        "on_time": on_time,
        "late": late,
        "missed": missed,
        "next": next_read,
        "requests": requests,
    }


def summarize(scans, cut, schedules, phases):
    patterns, info = opportunities(scans, cut)
    first = [0] * len(phases)
    for (_, bits, _), count in patterns.items():
        if bits:
            first[(bits & -bits).bit_length() - 2] += count
    cache = {}
    results = {}
    for key, chosen in schedules.items():
        slot = mask(chosen)
        if slot not in cache:
            cache[slot] = score(chosen, patterns)
        results[key] = cache[slot]
    return {
        **info,
        "first": first,
        "phases": phase_totals(phases, first),
        "arms": results,
    }


def phase_totals(phases, counts):
    totals = dict.fromkeys(PHASES, 0)
    for p, n in zip(phases, counts, strict=True):
        totals[p] += n
    return totals


def select_hour(arms):
    limit = arms["cap24"]["requests"]["100"]

    def rank(h):
        record = arms["utc" + str(h)]
        cost = record["requests"]["100"]
        if cost <= limit:
            return (0, -record["on_time"], cost, h)
        return (1, cost, -record["on_time"], h)

    hour = min(range(24), key=rank)
    unrestricted = min(
        range(24),
        key=lambda h: (
            -arms[f"utc{h}"]["on_time"],
            arms[f"utc{h}"]["requests"]["100"],
            h,
        ),
    )
    return {
        "hour": hour,
        "within_cap": not rank(hour)[0],
        "posthoc_unrestricted_hour": unrestricted,
    }


def manifest():
    raw = archive.MANIFEST.read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST_HASH:
        raise ValueError("Unexpected input manifest")
    return archive.validate_files(json.loads(raw))


def replay(name, files):
    times, boundaries, phases = windows(name, files)
    schedules = policies(times, boundaries)
    scans = []
    for row in files:
        prices, _ = archive.scan(archive.ROOT / "artifacts/steam", row)
        scans.append(prices)
    counts = Counter(k % len(archive.MARKETS) for k in scans[0])
    enrolled = [counts[i] for i in range(len(archive.MARKETS))]
    return {
        "acquisition_delay_s": [t - boundaries[0] for t in times[4]],
        "registrations": enrolled,
        "schedules": schedules,
        "cuts": {str(c): summarize(scans, c, schedules, phases) for c in CUTS},
    }


def generate():
    files = manifest()
    panels = {}
    for i, name in enumerate(archive.EVENTS):
        panels[name] = replay(name, files[9 * i : 9 * i + 9])
        if i == 0:
            selected = select_hour(panels[name]["cuts"]["20"]["arms"])
    return {"fixed_control": selected, "panels": panels}


def check(ok):
    if not ok:
        raise ValueError("Unreconciled price-clock evidence")


def nonnegative(values):
    return all(type(n) is int and n >= 0 for n in values)


def verify(data):
    files = manifest()
    check(
        data.keys() == {"fixed_control", "panels"}
        and data["panels"].keys() == archive.EVENTS.keys()
    )
    for i, name in enumerate(archive.EVENTS):
        p = data["panels"][name]
        times, bounds, phases = windows(name, files[i * 9 : i * 9 + 9])
        schedules = policies(times, bounds)
        check(
            p["schedules"] == schedules
            and p["acquisition_delay_s"] == [t - bounds[0] for t in times[4]]
        )
        reg = p["registrations"]
        n = sum(reg)
        check(len(reg) == len(archive.MARKETS) and nonnegative(reg) and min(reg) > 0)
        check(p["cuts"].keys() == set(map(str, CUTS)))
        last = n
        for cut in CUTS:
            study = p["cuts"][str(cut)]
            first = study["first"]
            total = sum(first)
            check(
                len(first) == len(study["missing"]) == 8
                and nonnegative(first + study["missing"])
            )
            check(
                total <= last
                and all(
                    a + b <= n for a, b in zip(first, study["missing"], strict=True)
                )
            )
            check(
                0
                <= study["preceded_by_gap"]
                <= study["prior_gap"]
                <= min(total, sum(study["missing"]))
            )
            check(study["phases"] == phase_totals(phases, first))
            last = total
            check(study["arms"].keys() == schedules.keys())
            same = {}
            for key, chosen in schedules.items():
                arm = study["arms"][key]
                counts = [arm[f] for f in ("on_time", "late", "missed")]
                check(nonnegative(counts) and sum(counts) == total)
                state = arm["next"]
                check(
                    state.keys() == set(NEXT)
                    and nonnegative(state.values())
                    and sum(state.values()) == arm["late"] + arm["missed"]
                    and state["eligible"] <= arm["late"]
                    and state["no_read"] == sum(first[chosen[-1] :])
                    and state["no_read"] <= arm["missed"]
                )
                check(arm["on_time"] == sum(first[t - 1] for t in chosen if t))
                check(arm == same.setdefault(tuple(chosen), arm))
                reads = arm["requests"]
                check(
                    reads.keys() == set(map(str, WIDTHS))
                    and nonnegative(reads.values())
                )
                order = [reads[str(w)] for w in WIDTHS]
                check(order == sorted(order, reverse=True))
                for w in WIDTHS:
                    check(cost(reg, w) <= reads[str(w)] <= cost(reg, w) * len(chosen))
            check(
                study["arms"]["all"]["requests"]["1"]
                == n * 9 - sum(count * (7 - j) for j, count in enumerate(first))
            )
    check(
        data["fixed_control"]
        == select_hour(data["panels"]["autumn"]["cuts"]["20"]["arms"])
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    args = cli.parse_args()
    data = generate() if args.replay or args.save else json.loads(REPORT.read_bytes())
    verify(data)
    body = (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()
    if args.save:
        REPORT.write_bytes(body)
    elif body != REPORT.read_bytes():
        raise ValueError("New replay differs")
    print(data["fixed_control"])
    for market, row in data["panels"].items():
        sub = row["cuts"]["20"]
        print(market, sum(row["registrations"]), sub["first"], sub["phases"])
        for key in (
            "all",
            "calendar",
            "fixed24",
            "cap24",
            "union24",
            "delayed24",
            "utc" + str(data["fixed_control"]["hour"]),
            "utc" + str(data["fixed_control"]["posthoc_unrestricted_hour"]),
        ):
            print(key, row["schedules"][key], sub["arms"][key])


if __name__ == "__main__":
    main()
