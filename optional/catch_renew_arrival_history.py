"""Past-only allocation of independent daily seller observations to a new device."""

import argparse
import gzip
import json
from collections import Counter
from datetime import date
from hashlib import sha256
from itertools import groupby, pairwise

from . import catch_renew_usual_history as weekly

ROOT = weekly.ROOT
source = weekly.source
OUT = ROOT / "results/measured/catch-renew-arrival-history.json"
PLAN = ROOT / "research/catch-renew-arrival-history-plan.ko.md"
PLAN_PIN = "1f3fbedc8c52ab99050cfbe74243e2aa8d93ca7ff67d3209d6c1e19ab1da9a81"
PIN = "4d0705a08817a43699b505d4024c00c0ff86828266c24518813570f3db091cfe"
NEXT_PLAN = PLAN.with_name("catch-renew-arrival-history-reservation-plan.ko.md")
NEXT_PIN = "6c24382c3be6486ab7ed6be7c5a745ff99ca298a179f8c9323c7b89911c967f5"
RESERVATIONS = OUT.with_name("catch-renew-arrival-history-reservation.json")
RES_PIN = "0964f093f10fa8338e2de3e6250ff94c89d952813b2cbfeb4413eed92aaae5fa"
LEADS = (1, 3, 5, 7)
SIGNALS = tuple((kind, n) for kind in ("edit", "lower", "large") for n in LEADS) + (
    ("selected", 5),
)
STRATEGIES = tuple(f"{kind}-{n}{extra}" for kind, n in SIGNALS for extra in ("", "+"))
LIMITS = (1, 3, 5, 10)
METHODS = ("low", "presence", "change", "weekly")
CAPS = ("initial", "day8", "fixed")
ARMS = ("allYesterday",) + tuple(f"{name}-{n}" for name in METHODS for n in LIMITS)
COUNTS = ("confirmed", "missingYesterday", "tooFew", "contradicted", "products", "peak")
CALENDAR = ("products", "validRows", "complete", "firstContacts")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent archive allocation evidence")


def inputs():
    need(
        source.digest(PLAN) == PLAN_PIN
        and source.digest(NEXT_PLAN) == NEXT_PIN
        and source.digest(weekly.OUT) == weekly.PIN
    )
    ref = json.loads(weekly.OUT.read_bytes())
    weekly.validate(ref)
    return ref["panels"]


def blank(arms=ARMS):
    return {
        "calendar": dict.fromkeys(CALENDAR, 0),
        "cost": {k: {"attempted": 0, "retained": 0} for k in arms},
        "requests": {
            k: {
                "entered": 0,
                "qualified": 0,
                "products": 0,
                "peak": 0,
                "arms": {a: dict.fromkeys(COUNTS, 0) for a in arms},
            }
            for k in CAPS
        },
    }


def daily(board, lo, hi):
    """Follow the UTC hour, price, shipping and fulfillment rules of the full panel."""
    for day in range(lo, hi + 1):
        if day not in board or board[day][0] % 86400 >= 3600:
            yield {}
        else:
            yield {
                (key, *q[2:]): q[0] + q[1]
                for key, q in board[day][1].items()
                if isinstance(q, tuple)
            }


def ordering(past, weekly_rank, index):
    """Only the previous seven public lists are available when scheduling today."""
    if not past:
        return {m: [] for m in METHODS}, {}
    prev = past[-1]
    seen = Counter()
    changes = Counter()
    before = {}
    for quotes in past:
        seen.update(quotes.keys())
        for k, amount in quotes.items():
            if k in before and before[k] != amount:
                changes[k] += 1
        before = quotes
    low = sorted(prev, key=lambda k: (prev[k], k))
    active = sorted(low, key=lambda k: -changes[k])
    if index % 7 == 1:
        weekly_rank = {k: i for i, k in enumerate(active)}
    return {
        "low": low,
        "presence": sorted(prev, key=lambda k: (-seen[k], k)),
        "change": active,
        "weekly": sorted(low, key=lambda k: weekly_rank.get(k, len(weekly_rank))),
    }, weekly_rank


def schedule(days, cost, priority=None):
    """A requested but unavailable quote still consumes one unit."""
    saved = {m: [] for m in METHODS}
    weekly_rank = {}
    for i, today in enumerate(days):
        orders, weekly_rank = ordering(days[max(0, i - 7) : i], weekly_rank, i)
        if priority is not None:
            priority.append(set(orders["change"][:5]))
        prior = days[i - 1] if i else {}
        cost["allYesterday"]["attempted"] += len(prior)
        cost["allYesterday"]["retained"] += len(prior.keys() & today.keys())
        for m, order in orders.items():
            selected = {}
            kept = 0
            for n in range(1, LIMITS[-1] + 1):
                if n <= len(order) and order[n - 1] in today:
                    selected[order[n - 1]] = n
                    kept += 1
                if n in LIMITS:
                    counts = cost[f"{m}-{n}"]
                    counts["attempted"] += min(n, len(order))
                    counts["retained"] += kept
            saved[m].append(selected)
    return saved


def bookings(days, priority, summary):
    """Counterfactual announcements. Today's and future values inform this comparison only."""
    requests = {f"{kind}-{n}": [set() for _ in days] for kind, n in SIGNALS}
    for t, today in enumerate(days):
        if not t:
            continue
        for key, amount in today.items():
            before = days[t - 1].get(key)
            if before is None or before == amount:
                continue
            families = ["edit"]
            if amount < before:
                families.append("lower")
                if 100 * amount <= 95 * before:
                    families.append("large")
                if t >= 5 and key in priority[t - 5]:
                    families.append("selected")
            for kind in families:
                summary["notices"][kind] += 1
                for n in (5,) if kind == "selected" else LEADS:
                    agenda = requests[f"{kind}-{n}"]
                    for i in range(max(1, t - n), t):
                        if key in days[i - 1]:
                            agenda[i].add(key)
    for name, sets in list(requests.items()):
        requests[name + "+"] = [a | b for a, b in zip(sets, priority, strict=True)]
    for name, sets in requests.items():
        row = summary["cost"][name]
        for today, chosen in zip(days, sets, strict=True):
            row["attempted"] += len(chosen)
            row["retained"] += len(chosen & today.keys())
    return requests


def verdict(past, flags, target):
    """The device has today's independently checked price and an observed transition only if yesterday was kept."""
    if not flags[-1]:
        return "missingYesterday"
    if (
        sum(
            value >= target and captured
            for value, captured in zip(past, flags, strict=True)
        )
        >= 5
    ):
        return "confirmed"
    return "tooFew"


def assess(row, prior, target, masks):
    row["entered"] += 1
    ok = sum(x >= target for x in prior) >= 5
    row["qualified"] += ok
    for a, flags in masks.items():
        outcome = verdict(prior, flags, target)
        if ok:
            row["arms"][a][outcome] += 1
        elif outcome == "confirmed":
            row["arms"][a]["contradicted"] += 1


def masks(key, day, days, saved):
    result = {
        "allYesterday": [j > 0 and key in days[j - 1] for j in range(day - 7, day)]
    }
    for name in METHODS:
        ranks = [
            selected.get(key, LIMITS[-1] + 1) for selected in saved[name][day - 7 : day]
        ]
        for n in LIMITS:
            result[f"{name}-{n}"] = [pos <= n for pos in ranks]
    return result


def direct(days, day, key, prior, threshold, totals):
    """Separate a qualifying case's own reservation from earlier ones."""
    if sum(x >= threshold for x in prior) < 5:
        return
    total = days[day][key]
    peak = prior + [total]
    seen = [j > 0 and key in days[j - 1] for j in range(day - 7, day)]
    recent = [flag and j >= 2 for j, flag in enumerate(seen)]
    before = [
        flag and any(peak[k + 1] < peak[k] for k in range(j, min(j + 5, 7)))
        for j, flag in enumerate(seen)
    ]
    full = verdict(prior, seen, threshold) == "confirmed"
    need((verdict(prior, before, threshold) == "confirmed") == full)
    own = verdict(prior, recent, threshold) == "confirmed"
    totals["qualified"] += 1
    totals["direct"] += own
    totals["earlier"] += int(full and not own)
    totals["unavailable"] += not full
    totals["directLarge"] += own and 100 * total <= 95 * prior[-1]


def product(out, days, future=False, diagnostics=None):
    cal = out["calendar"]
    cal["products"] += 1
    cal["validRows"] += sum(map(len, days))
    if future:
        priority = []
        schedule(days, blank()["cost"], priority)
        reserved = bookings(days, priority, out)
    else:
        saved = schedule(days, out["cost"])
    settings = {}
    requests = out["requests"]
    start = {
        k: (r["qualified"], {a: c["confirmed"] for a, c in r["arms"].items()})
        for k, r in requests.items()
    }
    for i, today in enumerate(days):
        for key, amount in today.items():
            if key not in settings:
                cap, minimum = weekly.policies(amount)[0]
                settings[key] = (i, cap, minimum)
                continue
            first, cap, minimum = settings[key]
            if i < first + 7:
                continue
            last = days[i - 1].get(key)
            if last is None:
                continue
            prior = [daily_row.get(key) for daily_row in days[i - 7 : i]]
            if None in prior:
                continue
            cal["complete"] += 1
            cal["firstContacts"] += i == first + 7
            active = amount <= cap < last
            fixed = amount <= 5000 < last
            if not active and not fixed:
                continue
            if future:
                picked = {
                    arm: [key in d for d in store[i - 7 : i]]
                    for arm, store in reserved.items()
                }
            else:
                picked = masks(key, i, days, saved)
            if active:
                if diagnostics is not None:
                    direct(days, i, key, prior, amount + minimum, diagnostics)
                assess(requests["initial"], prior, amount + minimum, picked)
                if i == first + 7:
                    assess(requests["day8"], prior, amount + minimum, picked)
            if fixed:
                assess(requests["fixed"], prior, amount + 200, picked)
    for k, r in requests.items():
        delta = r["qualified"] - start[k][0]
        r["products"] += delta > 0
        r["peak"] = max(r["peak"], delta)
        for name, c in r["arms"].items():
            hits = c["confirmed"] - start[k][1][name]
            c["products"] += hits > 0
            c["peak"] = max(c["peak"], hits)


def panels(stream):
    """Iterate (panel label, product key, daily snapshots). Exhaust to verify source."""
    digest = sha256()
    windows = {
        str(k): tuple((date.fromisoformat(t) - source.DAY0).days for t in v)
        for k, v in source.WINDOWS.items()
    }

    def lines():
        for line in stream:
            digest.update(line)
            yield line.rstrip(b"\n").split(b"\t")

    seen = set()
    for key, group in groupby(lines(), lambda r: (r[0], r[1])):
        if key[0] == b"#":
            continue
        need(key not in seen)
        seen.add(key)
        label = key[0].decode()
        yield label, key[1], list(daily(source.parse(group), *windows[label]))
    need(digest.hexdigest() == weekly.DAILY)


def measure(stream, future=False, diagnostics=None):
    windows = tuple(str(k) for k in source.WINDOWS)
    output = {
        k: blank(STRATEGIES)
        | {"notices": dict.fromkeys(("edit", "lower", "large", "selected"), 0)}
        if future
        else blank()
        for k in windows
    }

    for label, _, days in panels(stream):
        product(
            output[label],
            days,
            future,
            diagnostics[label] if diagnostics is not None else None,
        )
    if future:
        return {
            "baseline": PIN,
            "plan": NEXT_PIN,
            "note": "Counterfactual advance notices from later prices. Not an observed or forecast event feed.",
            "panels": output,
        }
    return {
        "source": weekly.credit(),
        "plan": PLAN_PIN,
        "reference": weekly.PIN,
        "note": "Simulated archive allocations to prior-day seller lists. Only anonymous counts are included.",
        "panels": output,
    }


def counts(row, fields):
    need(
        set(row) == set(fields) and all(type(x) is int and x >= 0 for x in row.values())
    )


def accounting(section):
    cal = section["calendar"]
    counts(cal, CALENDAR)
    need(cal["firstContacts"] <= cal["complete"] <= cal["validRows"])
    cost = section["cost"]
    need(set(cost) == set(ARMS))
    full = cost["allYesterday"]
    for row in cost.values():
        counts(row, ("attempted", "retained"))
        need(
            row["retained"] <= row["attempted"] <= full["attempted"] <= cal["validRows"]
        )
        need(row["retained"] <= full["retained"])
    for n in LIMITS:
        need(len({cost[f"{name}-{n}"]["attempted"] for name in METHODS}) == 1)
    need(set(section["requests"]) == set(CAPS))
    for label, r in section["requests"].items():
        counts(
            {k: v for k, v in r.items() if k != "arms"},
            ("entered", "qualified", "products", "peak"),
        )
        need(set(r["arms"]) == set(ARMS))
        need(r["qualified"] <= r["entered"] <= cal["complete"])
        need(
            r["products"] <= cal["products"]
            and max(r["products"], r["peak"])
            <= r["qualified"]
            <= r["products"] * r["peak"]
        )
        if label == "day8":
            reference = section["requests"]["initial"]
            need(r["entered"] <= min(reference["entered"], cal["firstContacts"]))
            need(r["qualified"] <= reference["qualified"])
        for arm, c in r["arms"].items():
            counts(c, COUNTS)
            need(
                c["confirmed"] + c["missingYesterday"] + c["tooFew"] == r["qualified"]
                and c["contradicted"] == 0
            )
            need(
                max(c["products"], c["peak"])
                <= c["confirmed"]
                <= c["products"] * c["peak"]
            )
            need(c["products"] <= r["products"] and c["peak"] <= r["peak"])
            if label == "day8":
                need(
                    c["confirmed"]
                    <= section["requests"]["initial"]["arms"][arm]["confirmed"]
                )
        need(r["arms"]["allYesterday"]["missingYesterday"] == 0)
        for method in METHODS:
            previous = None
            for key in [*(f"{method}-{n}" for n in LIMITS), "allYesterday"]:
                if previous:
                    left, right = r["arms"][previous], r["arms"][key]
                    need(
                        cost[previous]["retained"] <= cost[key]["retained"]
                        and cost[previous]["attempted"] <= cost[key]["attempted"]
                    )
                    need(left["missingYesterday"] >= right["missingYesterday"])
                    for field in ("confirmed", "products", "peak"):
                        need(left[field] <= right[field])
                previous = key


def validate(data):
    ref = inputs()
    need(
        data["source"] == weekly.credit()
        and data["plan"] == PLAN_PIN
        and data["reference"] == weekly.PIN
    )
    need(set(data["panels"]) == set(ref))
    for label, s in data["panels"].items():
        accounting(s)
        base = ref[label]
        for key in ("products", "validRows", "complete"):
            need(s["calendar"][key] == base["calendar"][key])
        for policy, name in (("initial", "cap95drop5"), ("fixed", "cap50usdDrop2usd")):
            expected = base["policies"][name]
            row = s["requests"][policy]
            for k in ("entered", "qualified"):
                need(row[k] == expected["counts"][k])
            need(
                row["products"] == expected["products"]["qualified"]
                and row["peak"] == expected["maxPerProduct"]["qualified"]
            )


def reservation_checks(data, base):
    need(
        data["plan"] == NEXT_PIN
        and data["baseline"] == PIN
        and set(data["panels"]) == set(base["panels"])
    )
    for panel, s in data["panels"].items():
        reference = base["panels"][panel]
        need(s["calendar"] == reference["calendar"])
        announcements = s["notices"]
        counts(announcements, ("edit", "lower", "large", "selected"))
        need(
            announcements["selected"] <= announcements["lower"] <= announcements["edit"]
            and announcements["large"] <= announcements["lower"]
        )
        need(set(s["cost"]) == set(STRATEGIES))
        need(set(s["requests"]) == set(CAPS))
        for name, cost in s["cost"].items():
            counts(cost, ("retained", "attempted"))
            need(cost["retained"] <= cost["attempted"])
            for field in cost:
                need(cost[field] <= reference["cost"]["allYesterday"][field])
                if name.endswith("+"):
                    a, b = (
                        s["cost"][name[:-1]][field],
                        reference["cost"]["change-5"][field],
                    )
                    need(max(a, b) <= cost[field] <= a + b)
        for label, info in s["requests"].items():
            old = reference["requests"][label]
            need(
                set(info) == set(old)
                and all(
                    info[k] == old[k]
                    for k in ("qualified", "entered", "peak", "products")
                )
            )
            arms = info["arms"]
            need(set(arms) == set(STRATEGIES))
            for name, row in arms.items():
                counts(row, COUNTS)
                need(
                    row["confirmed"] + row["missingYesterday"] + row["tooFew"]
                    == old["qualified"]
                    and not row["contradicted"]
                )
                need(row["confirmed"] <= old["arms"]["allYesterday"]["confirmed"])
                need(row["products"] <= old["products"] and row["peak"] <= old["peak"])
                need(
                    max(row["products"], row["peak"])
                    <= row["confirmed"]
                    <= row["products"] * row["peak"]
                )
                if name.endswith("+"):
                    need(
                        max(
                            old["arms"]["change-5"]["confirmed"],
                            arms[name[:-1]]["confirmed"],
                        )
                        <= row["confirmed"]
                    )
            for extra in ("", "+"):
                for family in ("edit", "lower"):
                    need(arms[f"{family}-7{extra}"] == old["arms"]["allYesterday"])
                for family in ("edit", "lower", "large"):
                    keys = [f"{family}-{n}{extra}" for n in LEADS]
                    for a, b in pairwise(keys):
                        need(arms[a]["confirmed"] <= arms[b]["confirmed"])
                        need(s["cost"][a]["attempted"] <= s["cost"][b]["attempted"])
                for n in LEADS:
                    keys = [
                        f"{family}-{n}{extra}" for family in ("large", "lower", "edit")
                    ]
                    for a, b in pairwise(keys):
                        need(arms[a]["confirmed"] <= arms[b]["confirmed"])
                        need(s["cost"][a]["attempted"] <= s["cost"][b]["attempted"])
                need(
                    arms["selected-5" + extra]["confirmed"]
                    <= arms["lower-5" + extra]["confirmed"]
                )


def replay(future=False, diagnostics=None):
    with gzip.open(source.CACHE, "rb") as f:
        data = measure(f, future, diagnostics)
    if future:
        reservation_checks(data, read())
    else:
        validate(data)
    return data


def read():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    return data


def scenarios():
    raw = RESERVATIONS.read_bytes()
    need(sha256(raw).hexdigest() == RES_PIN)
    data = json.loads(raw)
    reservation_checks(data, read())
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--daily", action="store_true")
    args = p.parse_args()
    data = read()
    hypothetical = scenarios()
    if args.daily:
        need(replay() == data)
        diagnostics = {name: Counter() for name in data["panels"]}
        need(replay(True, diagnostics) == hypothetical)
        print("Five days only, before earlier reservations", diagnostics)
        for label, values in diagnostics.items():
            eligible = data["panels"][label]["requests"]["initial"]
            ceiling = eligible["arms"]["allYesterday"]["confirmed"]
            need(values["qualified"] == eligible["qualified"])
            need(values["direct"] + values["earlier"] == ceiling)
            need(values["unavailable"] == values["qualified"] - ceiling)
            need(values["directLarge"] == values["direct"])
    for label, section in data["panels"].items():
        baseline = section["requests"]["initial"]
        print(
            source.WINDOWS[int(label)][0],
            baseline["qualified"],
            "eligible",
            {
                "allYesterday": baseline["arms"]["allYesterday"]["confirmed"],
                **{k: baseline["arms"][f"{k}-5"]["confirmed"] for k in METHODS},
                "simulated5DayNotice": hypothetical["panels"][label]["requests"][
                    "initial"
                ]["arms"]["lower-5"]["confirmed"],
            },
        )


if __name__ == "__main__":
    main()
