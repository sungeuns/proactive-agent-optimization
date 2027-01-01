"""Paired price evidence at recovery and at decision. No live commerce calls."""

import csv
import hashlib
import json
import sys
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path

from . import catch_cross_qld as qld

ROOT = qld.ROOT
PLAN = ROOT / "research/catch-cross-plan.ko.md"
FILE = ROOT / "results/measured/catch-cross.json"
PLAN_SHA = "48336923b89afb0be2e7785aed1ceec9feb40ce94db09101419b67dcbd56d502"
PIN = "617a55507b84a1759e9e27d6e4b6621219eced2306c42c21677a493e411c7854"
EPOCH = datetime(2025, 1, 1, tzinfo=timezone.utc)
FUELS = ("Unleaded", "Diesel")
DISCOUNTS = (20, 0, 50)
DELAYS = (0, 15, 60)
SPAN = 180
DAY = 1440
KEYS = ("seen", "clock", "pair", "high", "bands", "full")
ARMS = (*KEYS, *("late_" + k for k in KEYS), "check_price", "check_high")
# Minute 0 = Jan 1 00:00 UTC. The grid is in Queensland local time.
GRID = range(31 * DAY - 600, 334 * DAY - 600, 360)


def require(ok):
    if not ok:
        raise ValueError("Price replay mismatch")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(x):
    return (
        json.dumps(x, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
    ).encode()


def bindings():
    code = Path(__file__).read_bytes()
    field = f'PIN = "{PIN}"'.encode()
    require(sha(PLAN.read_bytes()) == PLAN_SHA and code.count(field) == 1)
    return {
        "plan": PLAN_SHA,
        "source": qld.sources(),
        "loader": sha(Path(qld.__file__).read_bytes()),
        "program": sha(code.replace(field, b'PIN = ""')),
    }


def minute(s):
    d = datetime(
        int(s[6:10]),
        int(s[3:5]),
        int(s[:2]),
        int(s[11:13]),
        int(s[14:16]),
        tzinfo=timezone.utc,
    )
    require(d.strftime("%d/%m/%Y %H:%M") == s)
    return (d - EPOCH) // timedelta(minutes=1)


def group():
    data = {fuel: defaultdict(list) for fuel in FUELS}
    raw = 0
    for p in qld.verify():
        with p.open(encoding="utf-8-sig", newline="") as stream:
            for r in csv.DictReader(stream):
                raw += 1
                if r["Fuel_Type"] not in FUELS:
                    continue
                require(r["SiteId"].isdigit() and r["Price"].isdigit())
                data[r["Fuel_Type"]][int(r["SiteId"])].append(
                    (minute(r["TransactionDateutc"]), int(r["Price"]))
                )
    return raw, data


def timeline(seq, stats):
    rows = defaultdict(set)
    stats["input"] += len(seq)
    for t, v in seq:
        rows[t].add(v)
    stats["duplicates"] += len(seq) - sum(map(len, rows.values()))
    out = []
    for t, vs in sorted(rows.items()):
        v = next(iter(vs))
        if len(vs) > 1:
            reason = "conflict"
        elif v == 9999:
            reason = "unavailable"
        elif v < 500 or v > 3500:
            reason = "outside"
        else:
            reason = "valid"
        stats[reason] += 1
        out.append((t, v if reason == "valid" else None))
    return out


def enroll(rows, times, wake):
    start = wake - DAY
    i = bisect_right(times, start) - 1
    if i < 0:
        return "absent"
    if rows[i][1] is None:
        return "down"
    if start - times[i] > 31 * DAY:
        return "old"
    end = bisect_right(times, wake + max(DELAYS), i + 1)
    seq = [(start, rows[i][1])]
    for j in range(i + 1, end):
        stamp, v = rows[j]
        if v is None:
            return "gap"
        if v != seq[-1][1]:
            seq.append((stamp, v))
    return seq


def target(rows, cap, now):
    # Independent left-to-right answer, without consulting the published record.
    at = None
    previous = rows[0][1]
    for t, v in rows[1:]:
        if t > now:
            break
        if v > cap:
            at = None
        elif previous > cap:
            at = t
        previous = v
    return at, previous


def pack(rows, at):
    # Snapshot includes the state effective right at the left edge.
    good = [r for r in rows if r[0] <= at]
    value = good[-1][1]
    bands = []
    best = value
    for later, before in pairwise(reversed(good)):
        if later[0] <= at - SPAN:
            break
        if before[1] > best:
            best = before[1]
            bands.append((later[0], best))
    return {
        "seen": [(at, value)],
        "clock": good[-1:],
        "pair": good[-2:],
        "high": (value, best),
        "bands": (value, bands),
        "full": good,
    }


def decide(snapshot, initial, cap, now):
    # Returns the claimed purchase amount, or None for silence.
    value, high = snapshot["high"]
    bands = snapshot["bands"][1]
    votes = {
        "high": value if value <= cap < high else None,
        "bands": value
        if value <= cap and any(p > cap and t > now - SPAN for t, p in bands)
        else None,
    }
    for name in ("seen", "clock", "pair", "full"):
        path = snapshot[name]
        entry = None
        for stamp, amount in reversed(path):
            if amount > cap:
                break
            entry = stamp
        else:
            if initial <= cap:
                entry = None
        votes[name] = path[-1][1] if entry is not None and entry > now - SPAN else None
    return votes


def vote(rows, wake, cap, delay, early, late):
    now = wake + delay
    at, current = target(rows, cap, now)
    truth = current if at is not None and at > now - SPAN else None
    first = rows[0][1]
    old = decide(early, first, cap, now)
    fresh = decide(late, first, cap, now)
    require(fresh["high"] == fresh["full"] == fresh["bands"] == truth)
    check = old["bands"] is not None
    votes = {
        **old,
        **{"late_" + k: v for k, v in fresh.items()},
        "check_price": current if check and old["bands"] == current else None,
        "check_high": fresh["high"] if check else None,
    }
    return at, truth, current, votes


def newcell():
    return {
        "eligible": 0,
        "border": 0,
        "extra": 0,
        "after": 0,
        "outcomes": {a: [0, 0, 0] for a in ARMS},
    }


def measure(cell, at, truth, current, votes, wake, delay):
    if truth is not None:
        cell["eligible"] += 1
        cell["border"] += int(at <= wake + delay - 150)
        cell["after"] += int(at > wake)
    if votes["bands"] is not None and delay:
        cell["extra"] += 1
    for name, claim in votes.items():
        if claim is None:
            continue
        # Mutually exclusive: correct candidate; ineligible; eligible wrong price.
        cell["outcomes"][name][
            1 if truth is None else 0 if claim == current else 2
        ] += 1


def panel(sites):
    out = {str(cut): {str(d): newcell() for d in DELAYS} for cut in DISCOUNTS}
    stats = Counter(sites=len(sites))
    examples = {}
    for sid, seq in sorted(sites.items()):
        rows = timeline(seq, stats)
        times = [t for t, _ in rows]
        for wake in GRID:
            history = enroll(rows, times, wake)
            if isinstance(history, str):
                stats[history] += 1
                continue
            stats["included"] += 1
            if len(history) == 1:
                continue  # no crossing and no claim in any arm
            stats["with_change"] += 1
            messages = {d: pack(history, wake + d) for d in DELAYS}
            early = messages[0]
            stats["multiple"] += int(len(early["bands"][1]) > 1)
            for cut in DISCOUNTS:
                cap = history[0][1] - cut
                for d in DELAYS:
                    at, truth, current, votes = vote(
                        history, wake, cap, d, early, messages[d]
                    )
                    measure(out[str(cut)][str(d)], at, truth, current, votes, wake, d)
                    if cut != 20:
                        continue

                    def keep(
                        kind, site=sid, when=wake, rows=history, limit=cap, delay=d
                    ):
                        if kind not in examples:
                            examples[kind] = {
                                "site": site,
                                "wake": when,
                                "rows": rows,
                                "cap": limit,
                                "delay": delay,
                            }

                    if d == 0 and truth and votes["pair"] is None:
                        keep("missed")
                    if d == 0 and not truth and votes["pair"]:
                        keep("stale")
                    if d == 60 and votes["high"] and not truth and not votes["bands"]:
                        keep("expired")
                    if (
                        d == 60
                        and truth
                        and votes["bands"]
                        and votes["bands"] != current
                    ):
                        keep("changed")
                    if d == 60 and truth and not votes["bands"]:
                        keep("new")
    return {"stats": dict(stats), "grid": out, "examples": examples}


def replay():
    raw, data = group()
    return {
        "sources": bindings(),
        "raw": raw,
        "fuels": {f: panel(data[f]) for f in FUELS},
    }


def audit(data):
    require(encode(data["sources"]) == encode(bindings()))
    require(set(data["fuels"]) == set(FUELS))
    require(data["raw"] >= sum(p["stats"]["input"] for p in data["fuels"].values()))
    for p in data["fuels"].values():
        counts = p["stats"]
        require(all(type(v) is int and v >= 0 for v in counts.values()))
        n = counts["included"]
        require(
            n + sum(counts.get(k, 0) for k in ("absent", "down", "old", "gap"))
            == len(GRID) * counts["sites"]
        )
        require(0 <= counts["multiple"] <= counts["with_change"] <= n)
        require(set(p["grid"]) == set(map(str, DISCOUNTS)))
        for cut in p["grid"].values():
            require(set(cut) == set(map(str, DELAYS)))
            for d, cell in cut.items():
                eligible = cell["eligible"]
                require(
                    0 <= cell["after"] <= eligible <= n
                    and 0 <= cell["border"] <= eligible
                )
                require(set(cell["outcomes"]) == set(ARMS))
                for a, res in cell["outcomes"].items():
                    yes, stale, wrong = res
                    require(all(type(num) is int and num >= 0 for num in res))
                    require(yes + wrong <= eligible and stale <= n - eligible)
                    if a.startswith("late_") or d == "0":
                        require(wrong == 0)
                    if a in ("late_high", "late_bands", "late_full"):
                        require(res == [eligible, 0, 0])
                    if d == "0" and a in KEYS:
                        require(res == cell["outcomes"]["late_" + a])
                require(cell["outcomes"]["bands"] == cell["outcomes"]["full"])
                require(
                    cell["extra"] == (sum(cell["outcomes"]["bands"]) if d != "0" else 0)
                )
                require(cell["outcomes"]["check_high"][1:] == [0, 0])
                require(cell["outcomes"]["check_price"][2] == 0)
        for item in p["examples"].values():
            require(
                item["wake"] in GRID
                and item["delay"] in DELAYS
                and item["cap"] == item["rows"][0][1] - 20
            )
            require(
                item["rows"][0][0] == item["wake"] - DAY
                and item["rows"][-1][0] <= item["wake"] + 60
            )
            require(all(a < b and v != w for (a, v), (b, w) in pairwise(item["rows"])))


def read():
    raw = FILE.read_bytes()
    require(sha(raw) == PIN)
    data = json.loads(raw)
    require(raw == encode(data))
    audit(data)
    return data


if __name__ == "__main__":
    require(sys.argv[1:] in ([], ["--replay"]))
    data = read()
    if sys.argv[1:]:
        require(encode(replay()) == encode(data))
    for fuel, p in data["fuels"].items():
        print(fuel, p["stats"]["included"], p["grid"]["20"]["0"]["eligible"])
