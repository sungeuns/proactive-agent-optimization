"""First eligible observed cut after enrolment. No network or real notifications."""

import argparse
import hashlib
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-renew-firstwake-history-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-firstwake-history.json"
INPUTS = OUT.with_name("catch-renew-calendar-inputs.json")
AUTUMN = OUT.with_name("catch-renew-spacing-inputs.json")
CITY = ROOT / "results/lantern-chime-history.json"
PINS = {
    PLAN.with_name(
        "catch-renew-firstwake-history-autumn.ko.md"
    ): "42b6d4db0aab82806e31b6cfdc99a44bd794576d01c2cdf27f6fe373abb690f7",
    AUTUMN: "c2a93c6dad7feed3e3df6bc65fbb0f39889d9387880b832042a56e3b35915eaf",
    PLAN.with_name(
        "catch-renew-firstwake-history-checks.ko.md"
    ): "d3c85e3978b6adb7cd2669e747d3bc1441940910aadf5366cc9e4c4c819cf8db",
    CITY: "44f60ac43d35f3fb402ff364255f0fda58c4549c4e564995b4473fd514ce8336",
    PLAN: "f592a555d2a71f3e2f4aac2a3115fa7321a596c7a52417f96c53b6e744a53a17",
    INPUTS: "2760e5737feba4b6f85836bf88f63b7318ce7aaa36fe10e7cc0c6d28c2b0189c",
    ROOT
    / "optional/catch_renew_calendar.py": "1f33e765abeddf84baed9c93c3e3aa30a2d1e9da2db388e20e2d2354e9afcab0",
    ROOT
    / "optional/store_prices.py": "038e85f3d2ae8f334e8141e12a81e75ebefb38fe939d43b18881c54d029a1bad",
    ROOT
    / "tools/offerwatch_renew_calendar.py": "554e30d2b80192baf59393df245b4fb15a1908d3b078fb517c7a1856860d6b75",
}
MARKETS = ("us", "de", "gb", "au", "ca", "jp", "br", "cn")
HOUR = 3600
DAY = 24 * HOUR
PIN = "ca4a9a2e7325203a595959e657301e7ff672fe786e1668768eafbc956d39b02b"


def need(ok):
    if not ok:
        raise ValueError("Inconsistent FirstWake historical replay")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stamp(iso):
    return int(datetime.strptime(iso, "%Y-%m-%dT%H:%M:%S%z").timestamp())


def schedules(files, autumn=False):
    dates = ("10-26",) if autumn else ("07-20", "08-03", "08-17", "08-31")
    events = [stamp(f"2026-{s}T17:00:00Z") for s in dates]
    times = [(stamp(f["start"]), stamp(f["end"])) for f in files]
    previous = 0
    for start, end in times:
        need(previous < start < end)
        previous = end
    windows = []
    for week in range(2 if autumn else 7):
        now = events[0] - (11 if autumn else 4) * DAY + week * 7 * DAY
        stop = now + 14 * DAY
        (event,) = [t for t in events if now < t < stop]
        need(event - now in (4 * DAY, 11 * DAY))
        idx = [i for i, (start, end) in enumerate(times) if now <= start and end < stop]
        need(len(idx) > 2 and times[idx[0]][1] < now + DAY)
        windows.append(
            {
                "now": now,
                "stop": stop,
                "event": event,
                "first": idx[0],
                "times": times[idx[0] + 1 : idx[-1] + 1],
            }
        )
    return windows


def masks(path):
    # The upstream parser encodes regular prices as negative and unknown as zero.
    need(path[0] < 0)
    cap = -path[0] * 4 // 5
    yes = missing = 0
    for i, p in enumerate(path[1:]):
        if 0 < p <= cap:
            yes |= 1 << i
        if p == 0:
            missing |= 1 << i
    return yes, missing


def reduce_archive(files, windows, autumn=False):
    from . import catch_renew_calendar as sales

    need(sales.MARKETS == MARKETS)
    audit = Counter(rows=0, invalid=0, repeated=0)
    stops = {w["first"]: w["first"] + len(w["times"]) for w in windows}
    source = sales.DATA.with_name("renew-spacing") if autumn else sales.DATA
    # Retain only the live fortnight of observations. Later first appearances
    # cannot add items to an earlier cohort.
    by_start = {}
    counts, baseline = [], []
    initial = set()
    for i, f in enumerate(files):
        rows = sales.read(f, audit, source)
        if i in stops:
            by_start[i] = {k: [p] for k, p in rows.items() if p < 0}
            if i == windows[0]["first"]:
                initial = set(by_start[i])
        for j, panel in list(by_start.items()):
            if j == i:
                continue
            for k, values in panel.items():
                values.append(rows.get(k, 0))
            if i == stops[j]:
                by_market = {m: Counter() for m in MARKETS}
                fixed = {m: Counter() for m in MARKETS}
                for k, path in panel.items():
                    market = MARKETS[k % 8]
                    key = masks(path)
                    by_market[market][key] += 1
                    if k in initial:
                        fixed[market][key] += 1
                for target, group in ((counts, by_market), (baseline, fixed)):
                    target.append(
                        {
                            m: [[a, b, n] for (a, b), n in sorted(groups.items())]
                            for m, groups in group.items()
                        }
                    )
                del by_start[j]
    need(len(counts) == len(windows) and not by_start)
    result = {"audit": dict(audit), "patterns": counts}
    if not autumn:
        result["initial"] = baseline
    return result


def metadata():
    for p, pin in PINS.items():
        need(digest(p) == pin)
    files = json.loads(INPUTS.read_bytes())
    need(len(files) == 140)
    return files, schedules(files)


def slots(window, targets):
    # Only the current time and the availability of the current scan matter.
    pending = sorted(set(targets))
    out = []
    for i, (start, _) in enumerate(window["times"]):
        if pending and start >= pending[0]:
            out.append(i)
            pending = [t for t in pending if t > start]
    return out


def daily(window):
    now = window["now"]
    return {d: slots(window, [now + DAY * d]) for d in range(1, 14)}


def first_index(mask):
    return (mask & -mask).bit_length() - 1


def rank_days(history):
    """Count first matches in completed cohorts only. Tie-break by earlier day."""
    if not history:
        return [4, 11]
    total = Counter({d: 0 for d in range(1, 14)})
    for window, market_patterns in history:
        counts = Counter()
        for patterns in market_patterns.values():
            for yes, _, n in patterns:
                if yes:
                    counts[first_index(yes)] += n
        days = daily(window)
        # All 13 goal days map to distinct available scans in this archive.
        need(len({i for indices in days.values() for i in indices}) == 13)
        for day, points in days.items():
            total[day] += counts[points[0]]
    return sorted(total, key=lambda d: (-total[d], d))[:2]


def policies(window, learned, fitted):
    now, event = window["now"], window["event"]
    monday1 = now + 4 * DAY
    monday2 = now + 11 * DAY
    other = monday1 if monday2 == event else monday2
    plans = {
        "announced": [event],
        "other": [other],
        "monday1": [monday1],
        "monday2": [monday2],
        "mid": [now + 7 * DAY],
        "early": [event - 12 * HOUR],
        "late": [event + 12 * HOUR],
        "next": [event + DAY],
        "weekly": [monday1, monday2],
        "retry": [event, event + DAY],
        "bracket": [event - 12 * HOUR, event + 12 * HOUR],
        "thirds": [now + d * 14 * DAY // 3 for d in (1, 2)],
    }
    for label, days in (("past", learned), ("retrospective", fitted)):
        plans[label] = [now + DAY * days[0]]
        plans[label + "2"] = [now + DAY * d for d in days]
    return {name: slots(window, goals) for name, goals in plans.items()}


def episode(yes, missing, times):
    """Consecutive observed positives from the earliest eligible scan."""
    if not yes:
        return -1, -1, "none"
    first = last = first_index(yes)
    while yes & 1 << (last + 1):
        last += 1
    if times[last][1] - times[first][1] >= 48 * HOUR:
        label = "long"
    elif last + 1 == len(times) or missing & 1 << (last + 1):
        label = "unknown"
    else:
        label = "short"
    return first, last, label


def score(patterns, times, choices):
    """Costs include uncensored non-events and users with no valid later price."""
    totals = Counter(
        enrolled=0,
        complete=0,
        opportunities=0,
        completeEligible=0,
        short=0,
        long=0,
        unknown=0,
        missingBeforeFirst=0,
    )
    first_counts = [0] * len(times)
    methods = {}
    costs = {}
    for name, points in choices.items():
        need(sorted(set(points)) == points and all(0 <= p < len(times) for p in points))
        costs[name] = Counter()
        methods[name] = Counter(
            first=0,
            during=0,
            later=0,
            completeFirst=0,
            short=0,
            long=0,
            unknown=0,
            adds=0,
            loses=0,
            reads=0,
            batches=0,
        )
    previous = (-1, -1)
    for yes, missing, n in patterns:
        need(all(type(x) is int for x in (yes, missing, n)) and n > 0)
        need(0 <= yes < (1 << len(times)) and 0 <= missing < (1 << len(times)))
        need(not (yes & missing) and previous < (yes, missing))
        previous = (yes, missing)
        totals["enrolled"] += n
        if missing == 0:
            totals["complete"] += n
        first, last, label = episode(yes, missing, times)
        if yes:
            first_counts[first] += n
            totals["opportunities"] += n
            totals[label] += n
            if missing == 0:
                totals["completeEligible"] += n
            if missing & ((1 << first) - 1):
                totals["missingBeforeFirst"] += n
        reference = first in choices["announced"]
        for name, points in choices.items():
            hit = -1
            stats = methods[name]
            for i in points:
                costs[name][i] += n
                if yes & (1 << i):
                    hit = i
                    break
            exact = hit != -1 and first == hit
            if exact:
                stats["first"] += n
                if not missing:
                    stats["completeFirst"] += n
            if hit != -1:
                if hit <= last:
                    stats["during"] += n
                    stats[label] += n
                else:
                    stats["later"] += n
            if exact and not reference:
                stats["adds"] += n
            if reference and not exact:
                stats["loses"] += n
    for name, lookups in costs.items():
        stats = methods[name]
        stats["reads"] = totals["enrolled"] + sum(lookups.values())
        stats["batches"] = (totals["enrolled"] + 99) // 100 + sum(
            (n + 99) // 100 for n in lookups.values()
        )
        need(stats["first"] <= stats["during"] <= totals["opportunities"])
        need(
            stats["first"]
            == methods["announced"]["first"] + stats["adds"] - stats["loses"]
        )
        need(stats["during"] == sum(stats[k] for k in ("long", "short", "unknown")))
    return {
        "eligibleByScan": first_counts,
        "totals": dict(totals),
        "methods": {k: dict(v) for k, v in methods.items()},
    }


def combine(cells):
    keys = cells[0].keys()
    need(all(row.keys() == keys for row in cells))
    return {
        k: (
            sum(row[k] for row in cells)
            if type(cells[0][k]) is int
            else combine([row[k] for row in cells])
        )
        for k in keys
    }


def summarize(data, windows, trained=None):
    pairs = list(zip(windows, data["patterns"], strict=True))
    fitted = rank_days(pairs)
    cohorts, markets = [], []
    for j, (w, panel) in enumerate(pairs):
        need(set(panel) == set(MARKETS))
        available = [(x, p) for x, p in pairs[:j] if x["stop"] <= w["now"]]
        learned = trained if trained is not None else rank_days(available)
        choices = policies(w, learned, fitted)
        rows = {}
        histogram = Counter()
        for m, patterns in panel.items():
            cell = score(patterns, w["times"], choices)
            histogram.update(dict(enumerate(cell.pop("eligibleByScan"))))
            rows[m] = cell
        markets.append(rows)
        cohorts.append(
            {
                "registrationIndex": w["first"],
                "eventDay": (w["event"] - w["now"]) // DAY,
                "completed": 7 if trained is not None else len(available),
                "trainedDays": learned,
                "scheduled": choices,
                "firstByScan": [histogram[i] for i in range(len(w["times"]))],
                **combine(list(rows.values())),
            }
        )
    per_market = combine(markets)
    return {
        "fittedDays": fitted,
        "cohorts": cohorts,
        "markets": per_market,
        "pooled": combine(list(per_market.values())),
    }


def matches(view, initial, rule):
    if view[0] <= 0:
        return False
    if rule == "amount":
        return True
    if rule == "dates":
        return view[:2] == initial[:2]
    need(rule == "terms")
    return view == initial


def notice_case(days, trace, rule):
    initial = trace[0]
    due, until = initial[:2]
    need(days[0] < due < until and len(days) == len(trace))
    on = days.index(due)
    need(days[on - 1] == due - 1)
    before = matches(trace[on - 1], initial, rule)
    attempts = {
        "due": [on],
        "next": [on + 1],
        "repeat": [on, on + 1],
        "soon": [1, 2],
        "preview": [on - 1] + ([on] if before else []),
    }
    seen = {
        i
        for i, (day, record) in enumerate(zip(days, trace, strict=True))
        if i > 0
        and day < until
        and record[0] <= day < record[1]
        and matches(record, initial, rule)
    }
    first = min(seen, default=None)
    stats = {
        "enrolled": 1,
        "eligible": int(bool(seen)),
        "before": int(before),
        "beforeAndDue": int(before and on in seen),
        "due": int(on in seen),
    }
    for name, indices in attempts.items():
        reads = 1
        hit = None
        for i in indices:
            if i == 0 or i >= len(days) or days[i] >= until:
                continue
            reads += 1
            if i in seen:
                hit = i
                break
        stats[name + "Policy"] = {
            "reads": reads,
            "hit": int(hit is not None),
            "first": int(hit is not None and hit == first),
        }
    return stats


def notices():
    doc = json.loads(CITY.read_bytes())
    epoch = date(1900, 1, 1)
    days = [(date.fromisoformat(r[1]) - epoch).days for r in doc["files"]]
    patterns = doc["groups"]["dense"]["patterns"]
    need(len({trace[0][0] for _, trace, _ in patterns}) == 1)
    result = {}
    for mode in ("amount", "dates", "terms"):
        cases = []
        for index, trace, n in patterns:
            scores = notice_case(days[index:], trace, mode)
            cases.extend([scores] * n)
        result[mode] = combine(cases)
    return result


def report(data, windows):
    need(data["audit"] == {"rows": 12807574, "invalid": 662188, "repeated": 0})
    need(data["autumn"]["audit"] == {"rows": 16173321, "invalid": 72377, "repeated": 0})
    need(data["patterns"][0] == data["initial"][0])
    for group, fixed in zip(data["patterns"], data["initial"], strict=True):
        for m in MARKETS:
            panel = {(a, b): n for a, b, n in group[m]}
            need(all(panel.get((a, b), 0) >= n for a, b, n in fixed[m]))
    full = summarize(data, windows)
    fixed = summarize({"patterns": data["initial"]}, windows)
    autumn = summarize(
        data["autumn"],
        schedules(json.loads(AUTUMN.read_bytes()), True),
        full["fittedDays"],
    )
    scores = full["pooled"]["methods"]
    weekly, retry = scores["weekly"], scores["retry"]
    extra = max(0, weekly["reads"] - retry["reads"])
    return {
        "pooled": full["pooled"],
        "initialRoster": fixed["pooled"],
        "us": full["markets"]["us"],
        "cohorts": [
            {k: v for k, v in x.items() if k != "methods"}
            | {
                "first": {k: v["first"] for k, v in x["methods"].items()},
                "during": {k: v["during"] for k, v in x["methods"].items()},
            }
            for x in full["cohorts"]
        ],
        "retrospectiveDays": full["fittedDays"],
        "autumn": {"pooled": autumn["pooled"], "cohorts": autumn["cohorts"]},
        "equalReadLowerBound": {
            "excess": extra,
            "first": max(0, weekly["first"] - extra),
            "during": max(0, weekly["during"] - extra),
        },
        "city": notices(),
    }


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify(replay=False):
    files, windows = metadata()
    need(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    result = report(data["observations"], windows)
    need(
        encode({"observations": data["observations"], "results": result})
        == OUT.read_bytes()
    )
    if replay:
        fresh = reduce_archive(files, windows)
        later = json.loads(AUTUMN.read_bytes())
        fresh["autumn"] = reduce_archive(later, schedules(later, True), True)
        need(encode(fresh) == encode(data["observations"]))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="also verify all 206 archived Steam price files",
    )
    result = verify(parser.parse_args().replay)
    values = result["pooled"]
    print(
        "FirstWake history verified",
        values["totals"]["enrolled"],
        "registrations,",
        values["totals"]["opportunities"],
        "first eligible observations,",
        result["city"]["amount"]["enrolled"],
        "product notices",
    )
