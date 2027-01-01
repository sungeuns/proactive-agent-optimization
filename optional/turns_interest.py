"""Replay finite, non-transferable daily checkout budgets on observed public prices."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import pool_interest as p

OUT = p.REPORT.with_name("turns-interest.json")
FOLLOW = p.REPORT.with_name("turns-interest-follow.json")
SAMPLES = {"main": (10, 5), "everyone": (100, 5), "closer": (100, 1)}
MONTHS = {
    "2019-Nov": p.SOURCES["cosmetics_november"][1],
    "2019-Dec": "f1be98b6d204c6500a873c0889efc05a063d8804e3e096309305f1b609aa2665",
    "2020-Jan": "21c81f5405cc9a8b5b07a35e14640bd799107832076216dcc835d18b057de055",
    "2020-Feb": "c87fb67bba9a4fe9937267d1d9fea83696c1106954a47efc684c866acec10b67",
}
MODES = ("fifo", "waiting", "daily", "users", "rotate")
EXTENDED = (*MODES, "fresh", "fresh_cycle")
LIMITS = (100, 500, 1000, 2500)
KINDS = ("open", "fixed", "changing")
T = 14


def archive(path, month):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    p.require(digest == MONTHS[month])
    panel = p.new_panel()
    profiles, prices, _, _ = panel
    sequence = {}
    total = used = 0
    first, last = "z", ""
    counts = Counter()
    ym = (
        month[:4]
        + "-"
        + {"Nov": "11", "Dec": "12", "Jan": "01", "Feb": "02"}[month[5:]]
    )
    with gzip.open(path, "rt", newline="", encoding="utf8") as f:
        rows = csv.reader(f)
        p.require(next(rows) == p.HEADER.split(","))
        for line, (stamp, event, product, _, _, _, price, user, _) in enumerate(rows):
            total += 1
            first, last = min(first, stamp), max(last, stamp)
            if stamp[:7] != ym or not 2 <= int(stamp[8:10]) <= 29:
                continue
            d = int(stamp[8:10]) - 2
            used += 1
            counts[d] += 1
            sku, owner = int(product), int(user)
            if d < T and event == "view":
                previous = profiles[owner].get(sku, 0) & p.DAYS
                if previous and previous.bit_count() == 1 and previous != 1 << d:
                    sequence[owner, sku] = (stamp, line)
            p.collect(panel, d, event, sku, owner, price)
    p.require(len(counts) == 2 * T)
    selected = {}
    for ident, rank in sequence.items():
        owner, sku = ident
        mask = profiles[owner][sku]
        if mask & p.PURCHASE:
            continue
        lastday = (mask & p.DAYS).bit_length() - 1
        start = prices[lastday][sku]
        if start:
            selected[ident] = (rank, start)
    samples = {}
    selected_order = sorted(selected, key=selected.get)
    sampled = {w for w in selected_order if p.assignment("cosmetics", w[0])[0] < 10}
    for key, (rate, discount) in SAMPLES.items():
        order = {
            w: i for i, w in enumerate(selected_order) if rate == 100 or w in sampled
        }
        public = [[] for _ in range(T)]
        for watch in order:
            _, sku = watch
            _, start = selected[watch]
            for i, catalog in enumerate(prices[T:]):
                price = catalog.get(sku)
                if price and price * 100 <= start * (100 - discount):
                    public[i].append(watch)
        samples[key] = (order, public)
    meta = {
        "source": p.BASE + "cosmetics/" + path.name,
        "sha256": digest,
        "rows": total,
        "included": used,
        "first": first,
        "last": last,
        "enrolled": len(sampled),
        "owners": len({w[0] for w in sampled}),
        "events_by_day": [counts[d] for d in range(2 * T)],
    }
    return meta, samples


def qualify(watch, d, kind):
    """Hidden from the allocator. A synthetic failed price check consumes one slot."""
    if kind == "open":
        return True
    u, item = watch
    salt = str(d) if kind == "changing" else "fixed"
    key = f"turns-v1|{salt}|{u}|{item}"
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") % 5 != 0


def allocate(
    mode, candidates, order, first, user_attempts, attempts, capacity, per_user, day
):
    """Use current candidates, enrollment order and earlier attempts only."""
    p.require(mode in EXTENDED and type(capacity) is int and capacity >= 0)
    p.require(type(per_user) is bool)

    def rank(w):
        if mode in ("fresh", "fresh_cycle"):
            return (
                first[w] != day,
                attempts[w] if mode == "fresh_cycle" else 0,
            ), order[w]
        if mode == "rotate":
            return attempts[w], order[w]
        if mode == "waiting":
            return first[w], order[w]
        return 0, order[w]

    queue = []
    local = Counter()
    for w in sorted(candidates, key=rank):
        u = w[0]
        n = local[u]
        if n and per_user:
            continue
        local[u] += 1
        age, seq = rank(w)
        earlier = user_attempts[u] if mode in ("users", "rotate", "fresh_cycle") else 0
        turn = 0 if mode in ("fifo", "waiting", "fresh") else n
        queue.append((age, earlier + turn, seq, w))
    return [t[-1] for t in sorted(queue)[:capacity]]


def replay(public, order, mode, limit, per_user, checkout):
    first, success = {}, {}
    calls, by_user = Counter(), Counter()
    day_load = []
    for d, rows in enumerate(public):
        candidates = [w for w in rows if w not in success]
        for w in candidates:
            first.setdefault(w, d)
        choice = allocate(
            mode, candidates, order, first, by_user, calls, limit, per_user, d
        )
        p.require(len(set(choice)) == len(choice) <= limit)
        if per_user:
            p.require(len({w[0] for w in choice}) == len(choice))
        won = []
        for w in choice:
            calls[w] += 1
            by_user[w[0]] += 1
            if checkout(w, d):
                success[w] = d
                won.append(w)
        day_load.append((len(choice), len(won), len({w[0] for w in won})))
    return success, calls, by_user, day_load


def score(run, valid, peak, baseline):
    success, calls, by_user, daily = run
    waits = sorted(d - valid[w][0] for w, d in success.items())
    p.require(all(d in valid[w] for w, d in success.items()))
    timely = {w for w, d in success.items() if d == valid[w][0]}
    missed = valid.keys() - success.keys()
    first_owners = {w[0] for w in valid}
    saved_owners = {w[0] for w in success}
    primary = {w for w in timely if valid[w][0] == peak}
    return {
        "checks": sum(calls.values()),
        "tried": len(calls),
        "people_checked": len(by_user),
        "calls_per_person_max": max(by_user.values(), default=0),
        "calls_per_watch_max": max(calls.values(), default=0),
        "first": len(timely),
        "late": len(waits) - len(timely),
        "absent": len(missed),
        "lost_once": sum(len(valid[w]) == 1 for w in missed),
        "lost_repeated": sum(len(valid[w]) >= 2 for w in missed),
        "lost_never_checked": sum(not calls[w] for w in missed),
        "p95_lag": waits[(95 * len(waits) - 1) // 100] if waits else None,
        "max_lag": max(waits, default=None),
        "never_served": len(first_owners - saved_owners),
        "reached": len(saved_owners),
        "peak_hits": len(primary),
        "peak_people": len({w[0] for w in primary}),
        "peak_max_one": max(Counter(w[0] for w in primary).values(), default=0),
        "gained": len(timely - baseline),
        "displaced": len(baseline - timely),
        "peak_assigned": daily[peak][0],
    }


def measure(order, public, kind):
    eligible = defaultdict(list)
    days = [Counter() for _ in public]
    for d, rows in enumerate(public):
        for w in rows:
            if qualify(w, d, kind):
                if w not in eligible:
                    days[d][w[0]] += 1
                eligible[w].append(d)
    peak = max(range(len(days)), key=lambda d: sum(days[d].values()))
    owners = days[peak]
    stats = {
        "first_daily": [sum(c.values()) for c in days],
        "eligible": len(eligible),
        "single_day": sum(len(v) == 1 for v in eligible.values()),
        "people": len({w[0] for w in eligible}),
        "peak_day": 16 + peak,
        "peak_people": len(owners),
        "peak_max_one": max(owners.values(), default=0),
        "peak_multi": sum(n > 1 for n in owners.values()),
        "peak_top_10": sum(n for _, n in owners.most_common(10)),
    }
    result = {}

    def checkout(w, d):
        return qualify(w, d, kind)

    for cap in LIMITS:
        for personal in (False, True):
            key = f"{cap}-{'one' if personal else 'all'}"
            arms = {}
            for mode in MODES:
                run = replay(public, order, mode, cap, personal, checkout)
                if mode == "fifo":
                    baseline = {w for w, d in run[0].items() if d == eligible[w][0]}
                arms[mode] = score(run, eligible, peak, baseline)
            result[key] = arms
    return {"population": stats, "cases": result}


def continuous(valid, win):
    """First uninterrupted run, reconstructed after assignment."""
    return sum(
        all(d in valid[w] for d in range(valid[w][0], end + 1))
        for w, end in win.items()
    )


def pressure(order, public, kind):
    valid = defaultdict(list)
    counts = [0] * len(public)
    for d, rows in enumerate(public):
        for w in rows:
            if qualify(w, d, kind):
                if w not in valid:
                    counts[d] += 1
                valid[w].append(d)
    peak = counts.index(max(counts))
    arms = {}

    def checkout(w, d):
        return qualify(w, d, kind)

    for mode in EXTENDED:
        run = replay(public, order, mode, 500, False, checkout)
        if mode == "fifo":
            baseline = {w for w, d in run[0].items() if d == valid[w][0]}
        row = score(run, valid, peak, baseline)
        row["continuous"] = continuous(valid, run[0])
        arms[mode] = row
    return {
        "eligible": len(valid),
        "people": len({w[0] for w in valid}),
        "enrolled": len(order),
        "peak": max(counts),
        "first_ceiling": sum(min(c, 500) for c in counts),
        "arms": arms,
    }


def evaluate(root, month):
    meta, samples = archive(root / (month + ".csv.gz"), month)
    print(month, meta["rows"], flush=True)
    main = {
        "source": meta,
        "runs": {kind: measure(*samples["main"], kind) for kind in KINDS},
    }
    follow = {
        name: {kind: pressure(*pair, kind) for kind in ("open", "fixed")}
        for name, pair in samples.items()
    }
    return main, follow


def check_follow(data, follow):
    p.require(set(follow) == set(data))
    for month, rows in follow.items():
        p.require(set(rows) == set(SAMPLES))
        for label, run in rows.items():
            p.require(set(run) == {"open", "fixed"})
            for kind, r in run.items():
                p.require(0 <= r["people"] <= r["eligible"] <= r["enrolled"])
                p.require(0 <= r["peak"] <= r["eligible"])
                p.require(set(r["arms"]) == set(EXTENDED))
                base = r["arms"]["fifo"]["first"]
                for name, a in r["arms"].items():
                    p.require(
                        0 <= a["first"] <= a["continuous"] <= a["first"] + a["late"]
                    )
                    p.require(a["first"] + a["late"] + a["absent"] == r["eligible"])
                    p.require(a["reached"] + a["never_served"] == r["people"])
                    p.require(a["first"] <= r["first_ceiling"] <= r["eligible"])
                    p.require(a["first"] == base + a["gained"] - a["displaced"])
                    if name.startswith("fresh") and kind == "open":
                        p.require(a["first"] == r["first_ceiling"])
                    if label == "main" and name in MODES:
                        actual = {k: v for k, v in a.items() if k != "continuous"}
                        p.require(
                            actual
                            == data[month]["runs"][kind]["cases"]["500-all"][name]
                        )


def check(data):
    p.require(set(data) == set(MONTHS))
    for month, block in data.items():
        meta = block["source"]
        p.require(meta["sha256"] == MONTHS[month])
        p.require(meta["source"] == p.BASE + "cosmetics/" + month + ".csv.gz")
        p.require(0 < sum(meta["events_by_day"]) == meta["included"] <= meta["rows"])
        p.require(
            len(meta["events_by_day"]) == 2 * T and min(meta["events_by_day"]) > 0
        )
        p.require(set(block["runs"]) == set(KINDS))
        basic = block["runs"]["open"]["population"]
        for kind, run in block["runs"].items():
            stats = run["population"]
            hits = stats["eligible"]
            p.require(
                sum(stats["first_daily"])
                == hits
                <= basic["eligible"]
                <= meta["enrolled"]
            )
            p.require(len(stats["first_daily"]) == T)
            p.require(0 <= stats["people"] <= min(meta["owners"], hits))
            peak = max(stats["first_daily"])
            p.require(stats["peak_day"] == 16 + stats["first_daily"].index(peak))
            p.require(
                stats["peak_multi"]
                <= stats["peak_people"]
                <= min(peak, stats["people"])
            )
            p.require(
                stats["peak_max_one"]
                <= stats["peak_top_10"]
                <= min(peak, 10 * stats["peak_max_one"])
            )
            p.require(
                set(run["cases"])
                == {f"{limit}-{user}" for limit in LIMITS for user in ("one", "all")}
            )
            for case, arms in run["cases"].items():
                limit, rule = case.split("-")
                limit = int(limit)
                p.require(set(arms) == set(MODES))
                p.require(arms["fifo"]["gained"] == arms["fifo"]["displaced"] == 0)
                for a in arms.values():
                    p.require(
                        all(v is None or type(v) is int and v >= 0 for v in a.values())
                    )
                    p.require(a["first"] + a["late"] + a["absent"] == hits)
                    p.require(
                        a["absent"]
                        == a["lost_once"] + a["lost_repeated"]
                        >= a["lost_never_checked"]
                    )
                    p.require(a["lost_once"] <= stats["single_day"])
                    p.require(a["lost_repeated"] <= hits - stats["single_day"])
                    p.require(
                        a["first"] - arms["fifo"]["first"]
                        == a["gained"] - a["displaced"]
                    )
                    p.require(a["people_checked"] <= min(meta["owners"], a["tried"]))
                    p.require(a["reached"] + a["never_served"] == stats["people"])
                    p.require(a["reached"] <= a["people_checked"])
                    p.require(
                        a["reached"]
                        <= hits - a["absent"]
                        <= a["tried"]
                        <= a["checks"]
                        <= limit * T
                    )
                    p.require(
                        a["peak_max_one"]
                        <= a["peak_hits"]
                        <= a["peak_assigned"]
                        <= limit
                    )
                    p.require(
                        a["peak_people"] <= min(stats["peak_people"], a["peak_hits"])
                    )
                    p.require(a["peak_hits"] <= min(peak, a["first"]))
                    p.require(
                        a["calls_per_watch_max"] <= min(T, a["calls_per_person_max"])
                    )
                    if a["reached"]:
                        p.require(0 <= a["p95_lag"] <= a["max_lag"] < T)
                    else:
                        p.require(a["max_lag"] is None and a["p95_lag"] is None)
                    if rule == "one":
                        p.require(
                            a["calls_per_person_max"] <= T and a["peak_max_one"] <= 1
                        )
                    if kind == "open":
                        p.require(a["checks"] == hits - a["absent"])
                        p.require(a["lost_never_checked"] == a["absent"])
    ref = json.loads(p.PAGES.read_bytes())["november"]["cases"]["return-10-14"]
    nov = data["2019-Nov"]
    peak = json.loads(p.PEAK.read_bytes())["cosmetics_november"]["2019-11-02"]
    p.require(
        nov["source"]["enrolled"] == ref["enrolled"]
        and nov["source"]["owners"] == ref["people"]
    )
    p.require(nov["runs"]["open"]["population"]["first_daily"] == peak["first"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--archives",
        type=Path,
        help="Directory holding the four archived cosmetics files",
    )
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    if args.measure and not args.archives:
        parser.error("measure requires source files")
    if args.archives:
        report, follow = {}, {}
        for month in MONTHS:
            report[month], follow[month] = evaluate(args.archives, month)
    else:
        report = json.loads(OUT.read_bytes())
        follow = json.loads(FOLLOW.read_bytes())
    check(report)
    check_follow(report, follow)
    for path, result in ((OUT, report), (FOLLOW, follow)):
        raw = p.canonical(result)
        if args.measure and not path.exists():
            with path.open("xb") as dest:
                dest.write(raw)
        p.require(path.read_bytes() == raw)
    for month, block in report.items():
        print(
            month,
            {
                k: [r["first"], r["late"], r["reached"]]
                for k, r in block["runs"]["open"]["cases"]["500-all"].items()
            },
        )
