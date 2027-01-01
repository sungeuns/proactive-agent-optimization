"""Sub-day fuel crossing windows, counterfactual notifications and timing budgets."""

import json
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import accumulate, pairwise
from xml.etree import ElementTree
from zipfile import ZipFile

from . import catch_cross_fuel as fr
from . import catch_renew_queueonce_data as au

ROOT = fr.ROOT
OUT = ROOT / "results/catch-renew-dropline-prior.json"
PLAN = ROOT / "research/catch-renew-dropline-prior-plan.ko.md"
EXT = PLAN.with_name("catch-renew-dropline-prior-extension.ko.md")
PIN = "d964503bbbe697d017469a8b805b4e97e4d3791c991f1b24c3dec25c4895fcc3"
DAY = 86400
START = 118 * DAY
TRAIN = 90 * DAY
SPAN = 140 * DAY
END = START + SPAN
RATES = (20, 140, 560)
CAPS = (90, 98, 100)
LAGS = (60, 900, 3600, 21600)
WINDOWS = ("hour", "six", "all", "short")
LIMITS = (3600, 21600, SPAN)
Q = 1000000
MARKETS = ("Unleaded", "Diesel", "France")


def need(value):
    if not value:
        raise ValueError("inconsistent fuel replay")


def provenance():
    return {
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "additional": sha256(EXT.read_bytes()).hexdigest(),
        "qld": au.cross.qld.sources(),
        "fr": fr.sources()["credit"]
        | {
            "source": "Ministère de l’Économie, Prix des carburants, France. Annual 2025 diesel prices and interruptions.",
            "sha256": fr.ARCHIVES["2025"],
        },
        "changes": "2025 price reports only. Simulated training, enrollment, price windows, notice losses, timings and logical bytes. Aggregate research.",
    }


def enroll(key, rows, updated):
    n = bisect_right(rows, START, key=lambda r: r[0])
    if not n or not rows[n - 1][1] or not updated:
        return None
    valid = [(t - START, p) for t, p in rows if TRAIN <= t < END]
    past = [b[0] for a, b in pairwise(valid) if b[0] <= 0 and a[1] > b[1] > 0]
    current = [(0, rows[n - 1][1])]
    for t, p in valid:
        if t > 0 and p != current[-1][1]:
            current.append((t, p))
    return key, past, current


def markets():
    audit = {}
    raw, books = au.fuel_rows(ROOT / "artifacts")
    audit["allRows"] = raw
    for name, records in books.items():
        counts = Counter()
        items = []
        for key, events in records.items():
            rows = [(t * 60 + 36000, p or 0) for t, p in au.timeline(events, counts)]
            item = enroll(key, rows, any(TRAIN <= t <= START and p for t, p in rows))
            if item:
                items.append(item)
        yield name, items, dict(counts) | audit
    counts = Counter()
    items = []
    path = ROOT / "artifacts/station-prices/2025.zip"
    need(sha256(path.read_bytes()).hexdigest() == fr.ARCHIVES["2025"])
    with ZipFile(path) as f, f.open("PrixCarburants_annuel_2025.xml") as src:
        for _, place in ElementTree.iterparse(src):
            if place.tag != "pdv":
                continue
            counts["sites"] += 1
            if place.find('./horaires[@automate-24-24="1"]') is not None:
                state = Counter(automatic=1)
                updates, ts, prices = fr.trace(place, state)
                state["quotes"] = len(updates)
                counts.update(state)
                item = enroll(
                    int(place.attrib["id"]),
                    list(zip(ts, prices, strict=True)),
                    any(TRAIN <= t <= START for t in updates),
                )
                if item:
                    items.append(item)
            place.clear()
    yield "France", items, dict(counts)


def pattern(drops, step):
    slots = Counter()
    for t in drops:
        for i in range(4):
            phase = ((t + 899) // 900 + i) * 900 % step
            slots[phase] += 1
    return slots


def best(scores, default=0):
    return min(scores, key=lambda p: (-scores[p], p)) if scores else default


def runs(rows, cap):
    out = []
    start = None
    for (t, a), (now, b) in pairwise(rows):
        if start is not None and not 0 < b <= cap:
            out.append((start, now, "over" if b else "gap"))
            start = None
        if a > cap >= b > 0:
            start = now
    if start is not None:
        out.append((start, SPAN, "censored"))
    return out


def short(e):
    return e[2] != "censored" and e[1] - e[0] < DAY


def info(entries):
    result = Counter()
    for e in entries:
        x, y, state = e
        result[state] += 1
        if state != "censored":
            result["lt1"] += int(y - x < 3600)
            result["lt6"] += int(y - x < 21600)
            result["short"] += short(e)
    return result


def target(entries, when):
    i = bisect_right(entries, when, key=lambda v: v[0]) - 1
    return i if i >= 0 and when < entries[i][1] else None


def roll(entries, k, phase):
    step = SPAN // k
    return {
        i: t for i, (x, y, _) in enumerate(entries) if (t := x + (phase - x) % step) < y
    }


def confirm(entries, requests, lag, limit):
    result = {}
    checked = expired = duplicate = outside = 0
    for t, idx in requests:
        if checked >= limit:
            break
        when = t + lag
        if when >= SPAN:
            outside += 1
            continue
        checked += 1
        j = target(entries, when)
        if j is None or (idx is not None and idx != j):
            expired += 1
        elif j in result:
            duplicate += 1
        else:
            result[j] = when
    return result, checked, expired, duplicate, outside


def measure(entries, hits):
    hour = six = brief = 0
    for i, t in hits.items():
        e = entries[i]
        need(e[0] <= t < e[1])
        hour += t - e[0] < 3600
        six += t - e[0] < 21600
        brief += short(e)
    return hour, six, len(hits), brief


def avg(entries, k):
    # Integer micro-events for an expected count, rounded once per watch.
    values = [0, 0, 0, 0]
    for e in entries:
        span = e[1] - e[0]
        for j, ttl in enumerate(LIMITS):
            values[j] += min(SPAN, min(ttl, span) * k)
        if short(e):
            values[3] += min(SPAN, span * k)
    return tuple((n * Q + SPAN // 2) // SPAN for n in values)


def keep(key, t):
    return (
        int.from_bytes(sha256(f"dropline/{key}/{t}".encode()).digest()[:8], "big") % 5
        != 0
    )


def score(out, name, checks, signals, cost, values, scale=1):
    item = out.setdefault(name, Counter())
    item["checks"] += checks
    item["signals"] += signals
    item["bytes"] += checks * 48 + signals * cost
    for label, val in zip(WINDOWS, values, strict=True):
        item[label] += val * scale


def signals(out, entries, name, picks, limit, ndrops, retained, lag=60, reserved=0):
    hits, count, mistakes, repeats, boundary = confirm(
        entries, picks, lag, limit - reserved
    )
    if reserved:
        recovery = roll(entries, reserved, SPAN // reserved // 2)
        recovered = len(recovery.keys() - hits.keys())
        for i, t in recovery.items():
            hits[i] = min(hits.get(i, t), t)
    else:
        recovered = 0
    weak = name == "weak"
    # Outbound frames including lost notices are charged to the sender.
    score(
        out,
        name,
        count + reserved,
        ndrops,
        16 if weak else 24,
        measure(entries, hits),
        Q,
    )
    out[name].update(
        obsolete=mistakes,
        repeat=repeats,
        outside=boundary,
        recovered=recovered,
        unserved=len(picks) - count - boundary,
        offered=len(picks),
        received=retained,
    )
    return count


def middle(n, k):
    need(0 <= k <= n)
    return [(2 * i + 1) * n // (2 * k) for i in range(k)]


def matched(entries, drops, phase, calls, out):
    n = len(drops)
    for suffix, polls, weak in (
        ("Checks", calls, calls),
        ("Bytes", calls + n // 2, calls + n // 6),
    ):
        subset = [drops[i] for i in middle(n, min(weak, n))]
        hits, count, *_ = confirm(entries, subset, 60, weak)
        score(out, "weak" + suffix, count, n, 16, measure(entries, hits), Q)
        remaining = polls
        seen = {}
        for shift in (0, 12, 6, 18):
            for d in middle(140, min(140, remaining)):
                t = d * DAY + (phase + shift * 3600) % DAY
                i = target(entries, t)
                if i is not None:
                    seen[i] = min(seen.get(i, t), t)
            remaining -= min(remaining, 140)
        need(remaining == 0)
        score(out, "local" + suffix, polls, 0, 0, measure(entries, seen), Q)


def budget(entries, drops, precise, lost, phases, k, book):
    local, pooled = phases
    score(book, "uniform", k, 0, 0, avg(entries, k))
    for method, phase in (("local", local), ("pooled", pooled)):
        score(book, method, k, 0, 0, measure(entries, roll(entries, k, phase)), Q)
    n = len(drops)
    ok = n - lost[0]
    signals(book, entries, "weak", drops, k, n, n)
    count = signals(book, entries, "exact", precise, k, n, n)
    score(book, "sameChecks", count, 0, 0, avg(entries, count))
    per_cost = count + n // 2
    score(book, "sameBytes", per_cost, 0, 0, avg(entries, per_cost))
    if k == 140:
        matched(entries, drops, local, count, book)
    selected = lost[1]
    for name, slots in (("loss", 0), ("weekly", 20), ("daily", 140)):
        if slots < k:
            signals(book, entries, name, selected, k, n, ok, reserved=slots)


def threshold(lengths, hits):
    """Smallest common per-watch periodic count reaching 1/10 of exact successes."""
    if not hits:
        return 0
    ordered = sorted(lengths)
    sums = [0, *accumulate(ordered)]
    lo, hi = 0, SPAN
    while lo + 1 < hi:
        k = (lo + hi) // 2
        i = bisect_left(ordered, (SPAN + k - 1) // k)
        if 10 * (sums[i] * k + (len(ordered) - i) * SPAN) >= hits * SPAN:
            hi = k
        else:
            lo = k
    return hi


def study(name, items, audit):
    pool = {k: Counter() for k in RATES}
    for _, past, _ in items:
        for k in RATES:
            pool[k].update(pattern(past, SPAN // k))
    public = {k: best(v) for k, v in pool.items()}
    result = {
        str(p): {"base": Counter(), "limits": {str(k): {} for k in RATES}, "lag": {}}
        for p in CAPS
    }
    lengths = {p: defaultdict(list) for p in CAPS}
    for key, past, rows in items:
        drops = [(b[0], None) for a, b in pairwise(rows) if a[1] > b[1] > 0]
        identity = f"{name}/{key}"
        missing = {t for t, _ in drops if not keep(identity, t)}
        phases = {k: (best(pattern(past, SPAN // k), v), v) for k, v in public.items()}
        for p in CAPS:
            cap = rows[0][1] * p // 100
            entries = runs(rows, cap)
            precise = [(e[0], i) for i, e in enumerate(entries)]
            received = [u for u in precise if u[0] not in missing]
            group = result[str(p)]
            total = group["base"]
            total.update(info(entries))
            if rows[0][1] <= cap:
                first = next((v for _, v in rows[1:] if not 0 < v <= cap), None)
                total.update(
                    initialExitHigh=int(first is not None and first > cap),
                    initialExitGap=int(first == 0),
                    initialCensored=int(first is None),
                )
            total.update(
                watches=1,
                trained=int(bool(past)),
                startInside=int(rows[0][1] <= cap),
                sitesHit=int(bool(entries)),
                entries=len(entries),
                falls=len(drops),
                missing=len(missing),
                lost=len(precise) - len(received),
                training=len(past),
                changes=len(rows) - 1,
            )
            for e in entries:
                for label, deadline in zip(WINDOWS[:3], LIMITS, strict=True):
                    lengths[p][label].append(min(e[1] - e[0], deadline))
                if short(e):
                    lengths[p]["short"].append(e[1] - e[0])
            for lag in LAGS:
                hits, c, bad, repeats, boundary = confirm(
                    entries, precise, lag, len(precise)
                )
                values = measure(entries, hits)
                delay = group["lag"].setdefault(str(lag), Counter())
                delay.update(dict(zip(WINDOWS, values, strict=True)))
                delay.update(checks=c, closed=bad, truncated=boundary)
                need(not repeats)
            for k in RATES:
                budget(
                    entries,
                    drops,
                    precise,
                    (len(missing), received),
                    phases[k],
                    k,
                    group["limits"][str(k)],
                )
    for pct in CAPS:
        part = result[str(pct)]
        part["tenBoundary"] = {
            metric: threshold(
                lengths[pct][metric], part["limits"]["140"]["exact"][metric] // Q
            )
            for metric in WINDOWS
        }
    return {
        "audit": audit,
        "phase": {str(k): v for k, v in public.items()},
        "groups": result,
    }


def capture():
    result = {}
    for name, items, audit in markets():
        print(name, len(items), file=sys.stderr, flush=True)
        result[name] = study(name, items, audit)
    return {"inputs": provenance(), "markets": result, "units": Q}


def verify(doc):
    need(doc["inputs"] == provenance() and doc["units"] == Q)
    need(set(doc["markets"]) == set(MARKETS))
    for market in doc["markets"].values():
        need(set(market["groups"]) == set(map(str, CAPS)))
        for k in RATES:
            phase = market["phase"][str(k)]
            need(0 <= phase < SPAN // k and not phase % 900)
        for p, c in market["groups"].items():
            z = Counter(c["base"])
            need(z["sitesHit"] <= min(z["entries"], z["watches"]))
            need(z["trained"] <= z["watches"])
            need(
                z["initialExitHigh"] + z["initialExitGap"] + z["initialCensored"]
                == z["startInside"]
            )
            if z["startInside"]:
                need(z["sitesHit"] <= z["initialExitHigh"] + z["initialExitGap"])
            need(z["startInside"] == (z["watches"] if p == "100" else 0))
            need(z["lost"] <= z["missing"] <= z["falls"] <= z["changes"])
            need(z["entries"] == z["gap"] + z["over"] + z["censored"] <= z["falls"])
            need(z["lt1"] <= z["lt6"] <= z["short"] <= z["gap"] + z["over"])
            need(set(c["tenBoundary"]) == set(WINDOWS))
            for lag in LAGS:
                r = c["lag"][str(lag)]
                need(
                    r["checks"]
                    == r["all"] + r["closed"]
                    == z["entries"] - r["truncated"]
                )
                need(r["hour"] == (r["all"] if lag < 3600 else 0))
                need(r["six"] == (r["all"] if lag < 21600 else 0))
                need(r["short"] <= min(r["all"], z["short"]))
            for k in RATES:
                book = c["limits"][str(k)]
                exact = book["exact"]
                for name, u in book.items():
                    need(all(type(val) is int and val >= 0 for val in u.values()))
                    need(u["hour"] <= u["six"] <= u["all"] <= z["entries"] * Q)
                    need(u["short"] <= min(u["all"], z["short"] * Q))
                    need(u["all"] <= u["checks"] * Q)
                    need(
                        u["bytes"]
                        == 48 * u["checks"]
                        + u["signals"] * (16 if name.startswith("weak") else 24)
                    )
                    if name.endswith("Bytes"):
                        need(u["bytes"] <= exact["bytes"])
                    elif name.endswith("Checks"):
                        need(u["checks"] <= exact["checks"])
                    else:
                        need(u["checks"] <= z["watches"] * k)
                    if name in ("local", "pooled", "uniform"):
                        need(u["checks"] == z["watches"] * k and not u["signals"])
                    if "offered" in u:
                        reserved = {"weekly": 20, "daily": 140}.get(name, 0) * z[
                            "watches"
                        ]
                        need(
                            u["offered"]
                            == u["checks"] - reserved + u["unserved"] + u["outside"]
                        )
                        need(u["signals"] == z["falls"])
                        need(
                            u["offered"]
                            == (
                                z["falls"]
                                if name == "weak"
                                else z["entries"]
                                - (0 if name == "exact" else z["lost"])
                            )
                        )
                        need(
                            u["all"]
                            == (
                                u["checks"]
                                - reserved
                                - u["obsolete"]
                                - u["repeat"]
                                + u["recovered"]
                            )
                            * Q
                        )
                need(book["sameChecks"]["checks"] == exact["checks"])
                need(exact["hour"] == exact["all"])
    return doc


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(capture() == data)
    print("fuel cap_pct entries checks_limit method checks bytes hour six all short")
    for market, bank in data["markets"].items():
        for p, c in bank["groups"].items():
            for limit, book in c["limits"].items():
                for arm, r in book.items():
                    print(
                        market,
                        p,
                        c["base"]["entries"],
                        limit,
                        arm,
                        r["checks"],
                        r["bytes"],
                        *(round(r[x] / Q, 3) for x in WINDOWS),
                    )


if __name__ == "__main__":
    main()
