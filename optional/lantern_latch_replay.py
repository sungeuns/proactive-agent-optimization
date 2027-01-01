"""A conditional replay of a pending offer through later seller edits, without clocks."""

from collections import Counter
from itertools import pairwise

from . import lantern_sprint_trial as trial
from .lantern_flash_run import ROOT, SAMPLES, canonical, need, roster, route, seller
from .lantern_route_feed import read_table
from .lantern_route_trial import exact

OUT = ROOT / "results/lantern-latch-replay.json"
DELAYS = (0, 1, 2, 4, 8)
FORMATS = ("html", "json")
TABLES = ("current", "peak", "history")
POLICIES = ("frozen", "cancel", "same", "latest", "peak", "history")


def summarize(prices, table):
    """The first drop notice is already stored on the device."""
    need(prices and table in TABLES)
    if table == "current":
        return [prices[-1]]
    if table == "peak":
        return [prices[-1], max(prices)]
    # No need to repeat the initial price to replay every subsequent edit.
    return prices[1:] or prices


def blocks(states, drops):
    """Build public price paths on intersections of routing rules. No watch input."""
    need(states and all(route.binding(s) == route.binding(states[0]) for s in states))
    plans = [(route.partition(s), route.prices(s)) for s in states]
    cuts = sorted({lo for runs, _ in plans for lo, _, _ in runs})
    for first, last, previous, initial in drops:
        a, b = int(first), int(last) + 1
        edges = [a, *(p for p in cuts if a < p < b), b]
        for low, stop in pairwise(edges):
            code = f"{low:05d}"
            path = [values[route.locate(runs, code)] for runs, values in plans]
            need(previous > initial == path[0])
            yield code, f"{stop - 1:05d}", path


def table_rows(segments, table):
    rows = []
    for code, last, path in segments:
        data = summarize(path, table)
        if rows and int(rows[-1][1]) + 1 == int(code) and rows[-1][2:] == data:
            rows[-1][1] = last
        else:
            rows.append([code, last, *data])
    return rows


def lookup(rows, code):
    match = [r[2:] for r in rows if r[0] <= code <= r[1]]
    need(len(match) == 1)
    return match[0]


def proposals(initial, cap, delay, tables):
    need(initial <= cap)
    (latest,) = tables["current"]
    current, highest = tables["peak"]
    path = tables["history"]
    need(len(path) == max(delay, 1))
    return {
        "frozen": initial,
        "cancel": None if delay else initial,
        "same": initial if latest == initial else None,
        "latest": latest if latest <= cap else None,
        "peak": current if highest <= cap else None,
        "history": path[-1] if all(v <= cap for v in path) else None,
    }


def outcome(path, cap, offer):
    """False is an ended episode. Stale is wrong amount, which may overlap false."""
    need(path[0] <= cap)
    live = all(price <= cap for price in path)
    sent = offer is not None
    stale = sent and offer != path[-1]
    gone = sent and not live
    return {
        "correct": int(live and sent and not stale),
        "missed": int(live and not sent),
        "stale_live": int(live and stale),
        "false": int(gone),
        "revived": int(gone and path[-1] <= cap),
        "revived_same": int(gone and path[-1] == path[0]),
        "over_cap": int(gone and path[-1] > cap),
        "stale": int(stale),
        "sent": int(sent),
    }


def window(states, carts, delay):
    """Evaluate every eligible (starting revision, slot) once for this delay."""
    need(0 <= delay < len(states) == len(carts))
    totals = Counter()
    scores = {key: Counter() for key in POLICIES}
    size = {kind: Counter() for kind in FORMATS}
    users = roster()
    for i in range(1, len(states) - delay):
        initial = seller.intervals(states[i - 1], states[i])
        # Eligibility comes from the seller's price transition. Independently
        # verify both the presence and the absence of every device's candidate.
        cohort = []
        for watch in users:
            code, cap = watch["code"], watch["cap"]
            before, after = carts[i - 1][code], carts[i][code]
            row = [d[2:] for d in initial if d[0] <= code <= d[1]]
            exact(row, [[before, after]] if before > after else [])
            selected = bool(row and row[0][1] <= cap < row[0][0])
            need(selected == (after <= cap < before))
            if selected:
                cohort.append((watch, row[0][1]))
        if not initial:
            continue
        # Charge once even when no registered device has a matching budget.
        totals.update(public_drops=1, occupied_drops=int(bool(cohort)))
        segments = list(blocks(states[i : i + delay + 1], initial))
        parsed = {kind: {} for kind in FORMATS}
        for table in TABLES:
            rows = table_rows(segments, table)
            for kind in FORMATS:
                parsed[kind][table], length = read_table(rows, kind)
                size[kind][table] += length
        for watch, start in cohort:
            code, cap = watch["code"], watch["cap"]
            path = [c[code] for c in carts[i : i + delay + 1]]
            live = all(p <= cap for p in path)
            totals.update(
                starts=1,
                live=int(live),
                returned=int(not live and path[-1] <= cap),
                over_cap=int(path[-1] > cap),
            )
            choices = []
            for kind in FORMATS:
                decoded = {
                    key: lookup(rows, code) for key, rows in parsed[kind].items()
                }
                # Even an incorrect table value that does not change this
                # watch's decision is a failed cart cross-check.
                exact(decoded["current"], [path[-1]])
                exact(decoded["peak"], [path[-1], max(path)])
                exact(decoded["history"], path[1:] or path)
                choices.append(proposals(start, cap, delay, decoded))
            exact(*choices)
            expected = path[-1] if live else None
            for key in ("peak", "history"):
                exact(choices[0][key], expected)
            for key, offer in choices[0].items():
                scores[key].update(outcome(path, cap, offer))
    need(totals["starts"] == totals["live"] + totals["returned"] + totals["over_cap"])
    for score in scores.values():
        need(score["sent"] == score["correct"] + score["stale_live"] + score["false"])
        need(score["false"] == score["over_cap"] + score["revived"])
        need(totals["live"] == score["correct"] + score["stale_live"] + score["missed"])
    return {"cohort": dict(totals), "results": scores, "table_bytes": size}


def replay():
    doc = trial.load("repeat")
    exact(doc["sources"], trial.sprint.sources())
    trial.summarize(doc["record"], True)
    rows = doc["record"]["rows"]
    states = [r["full"][1][0]["state"] for r in rows]
    carts = [
        {
            code: int(sample[1]["cart"]["totals"]["total_price"])
            for code, sample in zip(SAMPLES, row["truth"], strict=True)
        }
        for row in rows
    ]
    result = {str(k): window(states, carts, k) for k in DELAYS}
    exact(result["0"]["cohort"]["starts"], 250)
    # A descriptive check only. The original harness already acknowledged its
    # candidates before applying these subsequent edits.
    overlap = [
        i + 1
        for i, (row, next_row) in enumerate(pairwise(rows))
        if row["notice"][1] and next_row["full"][2] < row["notice"][1]["expires"]
    ]
    return {
        "source": trial.PINS["repeat"],
        "clock_enforced": False,
        "next_publication_before_expiry_in_source": overlap,
        "states": len(states),
        "watches": len(roster()),
        "carts": sum(map(len, carts)),
        "delay": result,
    }


if __name__ == "__main__":
    report = replay()
    need(OUT.read_bytes() == canonical(report))
    for k, r in report["delay"].items():
        print(k, r["cohort"], r["table_bytes"]["json"])
