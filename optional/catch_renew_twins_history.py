"""Two fixed Amazon offers over calendar days. Offline simulation with no checkout traffic."""

import argparse
import json
import subprocess
from collections import Counter
from datetime import date
from functools import lru_cache
from hashlib import sha256
from itertools import groupby
from pathlib import Path

from . import catch_renew_outbid_stamp as stamp
from . import patrol_history as source
from .catch_renew_outbid_asin import integers
from .catch_renew_rival_asin import need

OUT = stamp.OUT.with_name("catch-renew-twins-history.json")
PIN = "b7840b4760345a3808c1a17e3983fa652c438eac95db76806d6c09c929cc0791"
PAIR_READER = "dfa6d5308657faad03c782ca233628474464a0b0b1545ca21786e8040d6c9fd3"
DAILY = "38aa58ae01808e6a3c1cd03429d2b408469ec59cf6e12b1a57bc2e79e7aeeb16"
DAYS = (1, 7, 14, 28)
ARMS = ("cheapest", "matched")
STRATA = ("complete", "gaps")
RULES = ("exact", "memory", "memoryRetry", "itemBest", "bits", "stamp", "retry", "best")
CENSOR = (
    "started",
    "noProduct",
    "offHour",
    "absent",
    "invalid",
    "scope",
    "interiorScope",
    "complete",
    "gaps",
)
POP = (
    "pairs",
    "opportunities",
    "equalStart",
    "equalLower",
    "bothLower",
    "bestSavingCents",
    "feeA",
    "feeB",
    "feeBoth",
    "feeBothEligible",
    "feeBothPossible",
    "revisedA",
    "revisedB",
    "revisedBoth",
    "revertedA",
    "revertedB",
    "gapA",
    "gapB",
    "gapBoth",
    "unknownBoth",
    "uncertainEligible",
    "uncertainEligiblePossible",
    "bothFeeRetry",
    "bothFeeRescue",
    "bothFeeDearer",
)
COST = (
    "checks",
    "seconds",
    "hitA",
    "hitB",
    "miss",
    "dearer",
    "extraCents",
    "lostCents",
)
CONCENTRATION = ("feeBoth", "uncertainEligible", "second", "rescue", "dearer")


def counts(keys):
    return Counter(dict.fromkeys(keys, 0))


def cases():
    return {
        "pop": counts(POP),
        **{k: counts(COST) for k in RULES},
        "products": counts(CONCENTRATION),
        "maximumPerProduct": counts(CONCENTRATION),
    }


def report():
    return {
        "products": 0,
        "calendar": counts(("attempts", "noProduct", "offHour", "noPair", "paired")),
        "cohorts": {
            arm: {
                str(d): {"censor": counts(CENSOR), **{k: cases() for k in STRATA}}
                for d in DAYS
            }
            for arm in ARMS
        },
    }


def credit():
    return {
        "archive": source.ZIP_SHA,
        "daily": DAILY,
        "reader": sha256(Path(source.__file__).read_bytes()).hexdigest(),
        "ranker": sha256(Path(stamp.__file__).read_bytes()).hexdigest(),
        "credit": source.CREDIT
        | {
            "changes": "Simulated two-seller checks in paper windows, UTC hour 00. Aggregate counts only, no seller, product or price rows."
        },
        "datesUTC": {str(k): list(v) for k, v in source.WINDOWS.items()},
    }


@lru_cache(maxsize=200000)
def rank(key):
    # Keys are anonymous serials assigned on first encounter by the daily reader.
    return sha256(b"twins/v1/" + key).digest(), key


def enrollment(board):
    groups = {}
    for k, q in board.items():
        if isinstance(q, tuple):
            groups.setdefault(q[2:], []).append(k)
    winner = stamp.base.pair(board)
    if not winner:
        return
    yield "cheapest", winner
    for keys in groups.values():
        keys.sort(key=rank)
        for j in range(1, len(keys), 2):
            a, b = keys[j - 1 : j + 1]
            if sum(board[b][:2]) < sum(board[a][:2]):
                a, b = b, a
            yield "matched", (a, b)


def outcome(r, order, totals, cap, again=False):
    if not order:
        need(min(totals) >= cap)
        return None
    i = order[0]
    take = again and len(order) > 1
    if take:
        r["seconds"] += 1
        if totals[order[1]] < totals[i]:
            i = order[1]
    r["checks"] += 1 + take
    best = min(totals)
    if totals[i] < cap:
        r["hitA" if i == 0 else "hitB"] += 1
        if totals[i] > best:
            r["dearer"] += 1
            r["extraCents"] += totals[i] - best
        return i
    if best < cap:
        r["miss"] += 1
        r["lostCents"] += cap - best
    return None


def review(r, start, end, revised, gaps):
    cap = sum(start[0])
    item = (end[0][0], end[1][0])
    totals = (sum(end[0]), sum(end[1]))
    best = min(totals)
    possible = best < cap
    changed = (start[0][1] != end[0][1], start[1][1] != end[1][1])
    unknown = (revised[0] or gaps[0], revised[1] or gaps[1])
    both = all(changed)
    eligible = max(item) < cap
    p = r["pop"]
    p["pairs"] += 1
    p["opportunities"] += possible
    p["equalStart"] += sum(start[1]) == cap
    p["bothLower"] += max(totals) < cap
    p["equalLower"] += possible and totals[0] == totals[1]
    p["bestSavingCents"] += max(0, cap - best)
    for i, s in enumerate("AB"):
        p["fee" + s] += changed[i]
        p["revised" + s] += revised[i]
        p["reverted" + s] += revised[i] and not changed[i]
        p["gap" + s] += gaps[i]
    p["feeBoth"] += both
    p["feeBothEligible"] += both and eligible
    p["feeBothPossible"] += both and possible
    p["revisedBoth"] += all(revised)
    p["gapBoth"] += all(gaps)
    p["unknownBoth"] += all(unknown)
    p["uncertainEligible"] += all(unknown) and eligible
    p["uncertainEligiblePossible"] += all(unknown) and eligible and possible
    if min(item) >= cap:
        return
    if possible:
        outcome(r["exact"], (int(totals[1] < totals[0]),), totals, cap)
    # Rank using remembered fees only among candidates whose item could qualify.
    memory = sorted(
        (i for i in (0, 1) if item[i] < cap), key=lambda i: item[i] + start[i][1]
    )
    remembered = outcome(r["memory"], memory, totals, cap)
    outcome(r["memoryRetry"], memory, totals, cap, eligible and remembered is None)
    by_item = sorted(memory, key=item.__getitem__)
    second = eligible and item[by_item[1]] < totals[by_item[0]]
    outcome(r["itemBest"], by_item, totals, cap, second)
    bit = stamp.plan(start, item, changed, cap)
    outcome(r["bits"], bit, totals, cap)
    order = bit if unknown == changed else stamp.plan(start, item, unknown, cap)
    first = outcome(r["stamp"], order, totals, cap)
    second = all(unknown) and eligible and first is None
    got = outcome(r["retry"], order, totals, cap, second)
    p["bothFeeRetry"] += both and second
    p["bothFeeRescue"] += both and second and possible
    p["bothFeeDearer"] += both and got is not None and totals[got] > best
    # To secure the minimum, try the lowest bound, then check a rival only
    # when its bound can still beat the first observed result AND the cap.
    floor = tuple(item[i] if unknown[i] else item[i] + start[i][1] for i in (0, 1))
    best_order = sorted(order, key=lambda i: (floor[i], unknown[i], i))
    second = len(best_order) == 2 and floor[best_order[1]] < totals[best_order[0]]
    outcome(r["best"], best_order, totals, cap, second)


def trace(days, day, key, q, maxdays):
    """Record each scheduled endpoint. Prior missing days invalidate only this seller's fee."""
    gap = scope = revised = False
    for delta in range(1, maxdays + 1):
        board = days.get(day + delta)
        current = board.get(key) if board else None
        if not isinstance(current, tuple):
            gap = True
        elif current[2:] != q[2:]:
            scope = True
        else:
            revised |= current[1] != q[1]
        if delta in DAYS:
            yield delta, (gap, scope, revised)


def adjudicate(r, target, day, key, start, flags):
    c = r["censor"]
    c["started"] += 1
    if target is None:
        c["noProduct"] += 1
        return
    if not target:
        c["offHour"] += 1
        return
    if key[0] not in target or key[1] not in target:
        c["absent"] += 1
        return
    end = (target[key[0]], target[key[1]])
    if any(not isinstance(q, tuple) for q in end):
        c["invalid"] += 1
        return
    if any(q[2:] != start[0][2:] for q in end):
        c["scope"] += 1
        return
    a, b = flags[key[0]][day], flags[key[1]][day]
    if a[1] or b[1]:
        c["interiorScope"] += 1
        return
    group = "gaps" if a[0] or b[0] else "complete"
    c[group] += 1
    review(
        r[group],
        (start[0][:2], start[1][:2]),
        (end[0][:2], end[1][:2]),
        (a[2], b[2]),
        (a[0], b[0]),
    )


def important(row):
    p = row["pop"]
    return (
        p["feeBoth"],
        p["uncertainEligible"],
        row["retry"]["seconds"],
        row["stamp"]["miss"],
        row["retry"]["dearer"],
    )


def panel(result, raw, bounds):
    lo, hi = bounds
    days = {
        d: (board if stamp % 86400 < 3600 else {})
        for d, (stamp, board, _) in raw.items()
        if lo <= d <= hi
    }
    result["products"] += 1
    c = result["calendar"]
    track = [
        (r[group], important(r[group]))
        for arm in result["cohorts"].values()
        for r in arm.values()
        for group in STRATA
    ]
    for t in range(lo, hi):
        c["attempts"] += 1
        if t not in days:
            c["noProduct"] += 1
            continue
        if not days[t]:
            c["offHour"] += 1
            continue
        board = days[t]
        pairs = list(enrollment(board))
        if not pairs:
            c["noPair"] += 1
            continue
        c["paired"] += 1
        maxdays = max(d for d in DAYS if d <= hi - t)
        flags = {
            k: dict(trace(days, t, k, board[k], maxdays))
            for k in {k for _, pair in pairs for k in pair}
        }
        for arm, key in pairs:
            start = (board[key[0]], board[key[1]])
            for d in DAYS:
                if d > maxdays:
                    break
                adjudicate(
                    result["cohorts"][arm][str(d)],
                    days.get(t + d),
                    d,
                    key,
                    start,
                    flags,
                )
    for r, prev in track:
        for k, a, b in zip(CONCENTRATION, prev, important(r), strict=True):
            r["products"][k] += b > a
            r["maximumPerProduct"][k] = max(r["maximumPerProduct"][k], b - a)


def measure(stream):
    result = {"source": credit(), "panels": {str(i): report() for i in source.WINDOWS}}
    windows = {
        str(i): tuple((date.fromisoformat(v) - source.DAY0).days for v in window)
        for i, window in source.WINDOWS.items()
    }
    digest = sha256()

    def records():
        for raw in stream:
            digest.update(raw)
            yield raw.rstrip(b"\n").split(b"\t")

    for (run, sku), lines in groupby(records(), lambda row: (row[0], row[1])):
        if run == b"#":
            continue
        label = run.decode()
        panel(result["panels"][label], source.parse(lines), windows[label])
    need(digest.hexdigest() == DAILY)
    return result


def replay():
    need(source.digest(source.SOURCE) == source.ZIP_SHA)
    command = [
        "tar",
        "--use-compress-program=pigz -p 1",
        "-xOf",
        source.SOURCE,
        "crawl1.txt",
        "crawl2.txt",
    ]
    with (
        subprocess.Popen(command, stdout=subprocess.PIPE) as archive,
        subprocess.Popen(
            ["mawk", source.SAMPLE], stdin=archive.stdout, stdout=subprocess.PIPE
        ) as daily,
    ):
        archive.stdout.close()
        with daily.stdout as stream:
            result = measure(stream)
        need(daily.wait() == 0 and archive.wait() == 0)
    return result


def check_row(row, group, n):
    need(set(row) == set(cases()))
    p = row["pop"]
    integers(p, POP)
    total = p["pairs"]
    possible = p["opportunities"]
    need(p["equalLower"] <= p["bothLower"] <= possible <= total)
    need(p["equalStart"] <= total and p["bestSavingCents"] >= possible)
    for s in "AB":
        need(p["feeBoth"] <= p["fee" + s] <= p["revised" + s] <= total)
        need(p["revised" + s] == p["fee" + s] + p["reverted" + s])
        need(
            p["gapBoth"] <= p["gap" + s] <= total
            and p["revisedBoth"] <= p["revised" + s]
        )
    need(p["gapA"] + p["gapB"] - p["gapBoth"] == (total if group == "gaps" else 0))
    need(p["feeBoth"] <= p["revisedBoth"] <= p["unknownBoth"] <= total)
    need(p["gapBoth"] <= p["unknownBoth"] <= p["revisedBoth"] + p["gapA"] + p["gapB"])
    need(p["feeBothEligible"] <= min(p["feeBoth"], p["uncertainEligible"]))
    need(p["feeBothPossible"] <= min(possible, p["feeBoth"]))
    need(p["uncertainEligiblePossible"] <= min(possible, p["uncertainEligible"]))
    need(p["uncertainEligible"] <= p["unknownBoth"])
    for rule in RULES:
        m = row[rule]
        integers(m, COST)
        hit = m["hitA"] + m["hitB"]
        first = m["checks"] - m["seconds"]
        need(m["seconds"] <= first <= total and m["dearer"] <= hit <= first)
        need(hit + m["miss"] == possible)
        need(m["miss"] <= m["lostCents"] and m["dearer"] <= m["extraCents"])
        need(m["lostCents"] + m["extraCents"] <= p["bestSavingCents"])
        if rule in ("exact", "memory", "bits", "stamp"):
            need(not m["seconds"])
        if rule not in ("memory", "bits", "stamp"):
            need(not m["miss"] and not m["lostCents"])
        if rule in ("exact", "best", "itemBest"):
            need(not m["dearer"] and not m["extraCents"])
    need(row["exact"]["checks"] == possible)
    need(
        possible
        <= row["bits"]["checks"]
        <= row["stamp"]["checks"]
        <= row["memory"]["checks"]
    )
    need(row["bits"]["miss"] == p["bothFeeRescue"] <= row["stamp"]["miss"])
    need(
        p["bothFeeRescue"]
        <= p["bothFeeRetry"]
        <= min(p["feeBothEligible"], row["retry"]["seconds"])
    )
    need(p["bothFeeDearer"] <= row["retry"]["dearer"])
    for one, retry, best in (
        ("stamp", "retry", "best"),
        ("memory", "memoryRetry", "itemBest"),
    ):
        baseline = row[one]
        follow = row[retry]
        need(baseline["miss"] <= follow["seconds"])
        need(
            baseline["dearer"] == follow["dearer"]
            and baseline["extraCents"] == follow["extraCents"]
        )
        for m in (follow, row[best]):
            need(m["checks"] - m["seconds"] == baseline["checks"])
    need(row["retry"]["seconds"] <= p["uncertainEligible"])
    need(row["stamp"]["miss"] <= p["uncertainEligiblePossible"])
    for metric in ("products", "maximumPerProduct"):
        integers(row[metric], CONCENTRATION)
    for k, count in zip(CONCENTRATION, important(row), strict=True):
        prods, peak = row["products"][k], row["maximumPerProduct"][k]
        need(prods <= n and max(peak, prods) <= count <= peak * prods)


def validate(data):
    need(sha256(Path(stamp.base.__file__).read_bytes()).hexdigest() == PAIR_READER)
    need(set(data) == {"panels", "source"} and data["source"] == credit())
    need(set(data["panels"]) == {"1", "2"})
    for run, panel_result in data["panels"].items():
        need(set(panel_result) == set(report()))
        n = panel_result["products"]
        need(n == {"1": 1180, "2": 987}[run])
        lo, hi = map(date.fromisoformat, source.WINDOWS[int(run)])
        c = panel_result["calendar"]
        integers(c, report()["calendar"])
        need(c["attempts"] == n * (hi - lo).days == sum(c.values()) - c["attempts"])
        arms = panel_result["cohorts"]
        need(set(arms) == set(ARMS))
        need(arms["cheapest"]["1"]["censor"]["started"] == c["paired"])
        for rows in arms.values():
            need(set(rows) == set(map(str, DAYS)))
            previous = None
            for days in DAYS:
                entry = rows[str(days)]
                need(set(entry) == {"censor", *STRATA})
                ctr = entry["censor"]
                stamp.reference.prior.integers(ctr, CENSOR)
                need(ctr["started"] == sum(ctr.values()) - ctr["started"])
                need(ctr["started"] >= arms["cheapest"][str(days)]["censor"]["started"])
                need(previous is None or ctr["started"] <= previous)
                previous = ctr["started"]
                if days == 1:
                    need(not ctr["gaps"] and not ctr["interiorScope"])
                for group in STRATA:
                    need(entry[group]["pop"]["pairs"] == ctr[group])
                    check_row(entry[group], group, n)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Stream both original panels from the pinned local archive.",
    )
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    if args.replay:
        need(data == replay())
    rows = [
        r["complete"]
        for p in data["panels"].values()
        for r in p["cohorts"]["matched"].values()
    ]
    print(
        "Matched complete pairs",
        sum(x["pop"]["pairs"] for x in rows),
        "both delivery fees changed",
        sum(x["pop"]["feeBoth"] for x in rows),
        "rescued",
        sum(x["stamp"]["miss"] for x in rows),
    )


if __name__ == "__main__":
    main()
