"""Compare anonymous wake policies on public Spot product-price clocks."""

import argparse
import hashlib
import json
import re
import subprocess
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from pao.core import require

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/surprise-history.json"
ARCHIVE = ROOT / "artifacts/spot"
MONTHS = {
    "2024-04": (30, "928f73221fbe54381607e4f415bed62cae17a985c3b1f9d6df432e882dcb38d0"),
    "2024-06": (30, "710646c24e4764866f969a7c655d82ae2c0d73a0fb1a364c42b988e650c7e3a1"),
    "2024-05": (31, "f7eaae0eefbbc6601c7f43fdf614f64d91e9dece6546607fe9b95267768e60e3"),
}
DAY = 86400
CONFIRM = 15
INTERVALS = (21600, 3600, 900, 300)
LIMITS = (5, 1, 10)


class Window(NamedTuple):
    times: tuple
    prices: tuple
    lost: tuple


def point(line, month):
    zone, name, os, price, time = line.rstrip().decode("ascii").split("\t")
    require(os == "Linux/UNIX" and re.fullmatch(r"[0-9]+\.[0-9]{6}", price))
    require(time.startswith(month + "-") and time.endswith("+00:00"))
    utc = datetime.fromisoformat(time)
    require(not utc.microsecond)
    second = (utc.day - 1) * DAY + utc.hour * 3600 + utc.minute * 60 + utc.second
    amount = int(price.replace(".", ""))
    require(amount > 0)
    return (zone, name), second, amount


def read(month):
    path = ARCHIVE / (month + ".tsv.zst")
    days, sha256 = MONTHS[month]
    require(hashlib.sha256(path.read_bytes()).hexdigest() == sha256)
    entries = defaultdict(list)
    selected = 0
    with subprocess.Popen(["zstd", "-dc", str(path)], stdout=subprocess.PIPE) as proc:
        for n, line in enumerate(proc.stdout, 1):
            if (
                line.startswith((b"apne2-az", b"euc1-az", b"use1-az"))
                and b"\tLinux/UNIX\t" in line
            ):
                key, t, p = point(line, month)
                if re.fullmatch("(apne2|euc1|use1)-az[0-9]+", key[0]):
                    entries[key].append((t, p))
                    selected += 1
        require(proc.wait() == 0)
    stats = {
        "sha256": sha256,
        "rows": n,
        "selected": selected,
        "products": len(entries),
        "days": days,
        "no_open": 0,
        "conflict": 0,
        "enrolled_products": 0,
    }
    windows = [[] for _ in range(days)]
    for (zone, name), seq in sorted(entries.items()):
        quotes = dict(seq)
        if len(quotes) != len(set(seq)):
            stats["conflict"] += 1
            continue
        if 0 not in quotes:
            stats["no_open"] += 1
            continue
        stats["enrolled_products"] += 1
        changes = sorted(quotes.items())
        i = 0
        for d in range(days):
            lo = d * DAY
            while i < len(changes) and changes[i][0] <= lo:
                last = changes[i][1]
                i += 1
            times, prices, lost = [0], [last], [False]
            while i < len(changes) and changes[i][0] < lo + DAY:
                t, p = changes[i]
                i += 1
                if p == last:
                    continue
                last = p
                k = f"{month}/{zone}/{name}/{t}".encode()
                times.append(t - lo)
                prices.append(p)
                lost.append(
                    int.from_bytes(hashlib.sha256(k).digest()[:4], "big") % 10 == 0
                )
            if len(times) > 1:
                windows[d].append(Window(tuple(times), tuple(prices), tuple(lost)))
    return stats, windows


def intervals(w, discount):
    threshold = w.prices[0] * (100 - discount) // 100
    spans = []
    for i, t in enumerate(w.times):
        if w.prices[i] > threshold:
            continue
        end = w.times[i + 1] if i + 1 < len(w.times) else DAY
        if spans and spans[-1][1] == t:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((t, end))
    return threshold, spans


def fixed(spans, period, offset):
    """Earliest fresh quote in a qualifying interval, inclusive start."""
    base = offset + CONFIRM
    for a, b in spans:
        t = base + max(0, (a - base + period - 1) // period) * period
        if t < b:
            return t
    return DAY


def polls(period, offset, stop):
    # Queries started strictly before a valid quote or cutoff.
    return max(0, (stop - offset + period - 1) // period)


def add(row, spans, t, n):
    row[3] += n
    if t < DAY:
        row[2] += 1
        if t < spans[0][1]:
            row[1] += 1
            row[0] += int(t < spans[0][0] + 900)


def train(panel):
    offsets = {}
    for period in INTERVALS:
        candidates = []
        for offset in range(0, period, period // 12):
            row = [0, 0, 0, 0]
            for _, spans in panel:
                t = fixed(spans, period, offset)
                add(row, spans, t, polls(period, offset, t))
            candidates.append((row[1], row[0], row[2], -row[3], -offset))
        offsets[period] = -max(candidates)[4]
    return offsets


LOSSES = ("ok", "tenth", "blackout")
DELAYS = (30, 600, 3600)
WAYS = ("change", "price", "target", "backup")
COLUMNS = ["first_15m", "first", "day", "quotes", "emitted", "lost", "late"]


def scores(w, threshold, spans, loss, lag, offset, rows):
    """Price messages emit on every revision. Only matching messages prompt a fresh read."""
    events = w.times
    prices = w.prices
    # The fields below count public deliveries for the full day, even after success.
    candidates = [[], [], []]
    total = len(events) - 1
    lost = late = target = missed = expired = 0
    for i in range(1, len(events)):
        t = events[i]
        low = prices[i] <= threshold
        edge = low and prices[i - 1] > threshold
        target += int(edge)
        if (loss == "tenth" and w.lost[i]) or (loss == "blackout" and t < 21600):
            lost += 1
            missed += int(edge)
            continue
        begin = t + lag
        if begin >= DAY:
            late += 1
            expired += int(edge)
            continue
        candidates[0].append(begin)
        if low:
            candidates[1].append(begin)
        if edge:
            candidates[2].append(begin)
    price = DAY
    for j, when in enumerate(candidates):
        row = rows[j]
        success = DAY
        if spans:
            for begin in when:
                end = begin + CONFIRM
                if end < DAY and prices[bisect_right(events, end) - 1] <= threshold:
                    success = end
                    break
        n = bisect_right(when, success - 1)
        add(row, spans, success, n)
        if j == 1:
            price = success
        if j == 2:
            row[4] += target
            row[5] += missed
            row[6] += expired
        else:
            row[4] += total
            row[5] += lost
            row[6] += late
    # Both schedules are active independently. Exactly coincident starts share a query.
    row = rows[3]
    stop = min(price, fixed(spans, 21600, offset))
    n = polls(21600, offset, stop)
    for t in candidates[1]:
        if t >= stop:
            break
        if (t - offset) % 21600 != 0:
            n += 1
    add(row, spans, stop, n)
    row[4] += total
    row[5] += lost
    row[6] += late


def evaluate(panel, count, offsets, discount):
    require(count >= len(panel))
    daily = {f"every_{k}": [0] * 7 for k in offsets}
    lostcases = (
        [(l, d) for l in LOSSES for d in DELAYS]
        if discount in (5, 1)
        else [("tenth", 600)]
    )
    routes = {(l, d): [[0] * 7 for _ in WAYS] for l, d in lostcases}
    stats = Counter(
        watches=count,
        changed=len(panel),
        eligible=0,
        first_lt_15m=0,
        first_lt_1h=0,
        first_censored=0,
        repeat=0,
    )
    for w in panel:
        limit, spans = intervals(w, discount)
        if spans:
            a, b = spans[0]
            stats["eligible"] += 1
            stats["first_lt_15m"] += int(b - a < 900)
            stats["first_lt_1h"] += int(b - a < 3600)
            stats["first_censored"] += int(b == DAY)
            stats["repeat"] += int(len(spans) > 1)
        for k, o in offsets.items():
            ok = fixed(spans, k, o)
            add(daily[f"every_{k}"], spans, ok, polls(k, o, ok))
        for (l, d), rows in routes.items():
            scores(w, limit, spans, l, d, offsets[21600], rows)
    for k, o in offsets.items():
        daily[f"every_{k}"][3] += (count - len(panel)) * polls(k, o, DAY)
    for (l, d), rows in routes.items():
        rows[3][3] += (count - len(panel)) * polls(21600, offsets[21600], DAY)
        for key, r in zip(WAYS, rows, strict=True):
            daily[f"{key}_{l}_{d}"] = r
    return {"summary": dict(stats), "policies": daily}


def measure():
    result = {"columns": COLUMNS, "source": {}, "phases": {}, "findings": {}}
    offsets = {}
    for month in sorted(MONTHS):
        info, days = read(month)
        result["source"][month] = info
        print(month, info, flush=True)
        if month == "2024-04":
            for cut in LIMITS:
                panel = [intervals(w, cut) for day in days[:7] for w in day]
                offsets[cut] = train(panel)
                result["phases"][str(cut)] = {
                    str(k): v for k, v in offsets[cut].items()
                }
            days = days[7:]
        panel = [w for day in days for w in day]
        count = info["enrolled_products"] * len(days)
        for cut in LIMITS:
            key = f"{month}_{cut}"
            result["findings"][key] = r = evaluate(panel, count, offsets[cut], cut)
            print(key, r["summary"], flush=True)
    return result


def verify(result):
    require(result["columns"] == COLUMNS)
    require(set(result["source"]) == set(MONTHS))
    require(set(result["findings"]) == {f"{m}_{c}" for m in MONTHS for c in LIMITS})
    for cut in LIMITS:
        phases = result["phases"][str(cut)]
        require(set(phases) == {str(n) for n in INTERVALS})
        require(all(phases[str(k)] in range(0, k, k // 12) for k in INTERVALS))
    for month, (days, digest) in MONTHS.items():
        src = result["source"][month]
        require(src["sha256"] == digest and src["days"] == days)
        require(
            src["products"]
            == src["enrolled_products"] + src["no_open"] + src["conflict"]
        )
        for cut in LIMITS:
            trial = result["findings"][f"{month}_{cut}"]
            s, p = trial["summary"], trial["policies"]
            require(
                s["watches"]
                == src["enrolled_products"] * (days - 7 if month == "2024-04" else days)
            )
            require(
                0
                <= s["first_lt_15m"]
                <= s["first_lt_1h"]
                <= s["eligible"]
                <= s["changed"]
                <= s["watches"]
            )
            require(len(p) == (40 if cut in (5, 1) else 8))
            for v in p.values():
                early, first, day, quotes, events, lost, late = v
                require(all(type(n) is int and n >= 0 for n in v))
                require(
                    early <= first <= day <= s["eligible"]
                    and day <= quotes
                    and late + lost <= events
                )
            for k in INTERVALS:
                r = p[f"every_{k}"]
                require(r[3] <= s["watches"] * (DAY // k) and not any(r[4:]))
            for name, v in p.items():
                if name.startswith("price_"):
                    stem = name[6:]
                    a = p["change_" + stem]
                    b = p["backup_" + stem]
                    target = p["target_" + stem]
                    require(v[4:] == a[4:] == b[4:] and v[4] >= target[4])
                    require(all(target[i] <= v[i] <= a[i] for i in range(3)))
                    require(
                        all(b[i] >= max(v[i], p["every_21600"][i]) for i in range(3))
                    )
                    require(v[3] <= v[4] - v[5] - v[6])
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--measure", action="store_true")
    action.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure or args.replay:
        data = verify(measure())
        if args.measure:
            with REPORT.open("x") as f:
                json.dump(data, f, indent=2, sort_keys=True)
                f.write("\n")
        else:
            require(json.loads(REPORT.read_bytes()) == data)
    else:
        verify(json.loads(REPORT.read_bytes()))
    print("Verified", REPORT.name)
