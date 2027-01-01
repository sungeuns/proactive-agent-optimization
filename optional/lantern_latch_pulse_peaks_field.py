"""Offline price proxy for bounded per-item suffix maxima and catalog change logs."""

import argparse
import hashlib
import json

from tools.sale_times import require, unique

from . import lantern_latch_pulse_quiet_field as prior

OUT = prior.OUT.with_name("lantern-latch-pulse-peaks-field.json")
PLAN = prior.PLAN.with_name("lantern-latch-pulse-peaks-field-plan.ko.md")
PLAN_SHA = "5aba5c94ffe9fd92b7f7c36ab8b172142df35ec82b696b6cad7fe1d37065de23"
PIN = "622848affeadb69b43bee0fe2e45de2d1c67aca1094b5fd60b7f438de78c9188"
LIMITS = (1, 2, 4, 8, 32, None)
WIDTHS = (1, 10)
LAGS = {"pricecatcher": (60,), "appliances": (60, 240)}
ANCHOR = prior.ANCHOR
WINDOW = prior.WINDOW
UNKNOWN = -1
COUNTS = ("groups", "watches", "current_starts", "reentries", "current_in_cap")
SCORE = ("exact_start", "false_start", "false_absence", "unknown", "reentries_missed")
SPACE = ("peak_item_pairs", "peak_group_pairs", "return_pairs", "items_cut")
LOG = ("peak_group_rows", "return_rows")
CONTROLS = ("changes", "changes_tail", "unlimited")


class Peaks:
    """Newest witnesses of strict suffix maxima, independent of a personal cap."""

    def __init__(self, limit):
        self.limit = limit
        self.cut = -1
        self.pairs = []

    def push(self, price, t):
        while self.pairs and self.pairs[-1][0] <= price:
            self.pairs.pop()
        self.pairs.append((price, t))
        if self.limit is not None and len(self.pairs) > self.limit:
            _, self.cut = self.pairs.pop(0)

    def query(self, cap, anchor):
        if self.pairs[-1][0] > cap:
            return None
        for price, t in reversed(self.pairs):
            if t < anchor:
                break
            if price > cap:
                return t + 1
        return UNKNOWN if self.cut >= anchor else None


def empty():
    return dict.fromkeys(COUNTS, 0) | {
        "catalog": {k: dict.fromkeys(SCORE + LOG, 0) for k in CONTROLS},
        "peaks": {
            str(n or "unlimited"): dict.fromkeys(SCORE + SPACE, 0) for n in LIMITS
        },
    }


def truth(row, cap, end):
    """Oracle scans every observed transition, including multiple re-entries."""
    start = None
    for t in range(ANCHOR + 1, end + 1):
        if row[t] > cap:
            start = None
        elif row[t - 1] > cap:
            start = t
    return start


def score(stats, answer, start, reentry):
    if answer == UNKNOWN:
        stats["unknown"] += 1
    elif answer is None:
        stats["false_absence"] += start is not None
    elif answer == start:
        stats["exact_start"] += 1
    else:
        stats["false_start"] += 1
    stats["reentries_missed"] += reentry and answer != start


def events(block, end):
    """Measured space includes change records from before the disconnection."""
    log = []
    occupied = peak = 0
    for t in range(1, end + 1):
        changes = {
            i: (row[t - 1], row[t])
            for i, row in enumerate(block)
            if row[t - 1] != row[t]
        }
        if changes:
            log.append((t, changes))
            occupied += len(changes)
            if len(log) > WINDOW:
                occupied -= len(log[-WINDOW - 1][1])
            peak = max(peak, occupied)
    return log, peak, occupied


def catalog_answer(log, item, cap, current, method):
    if current > cap:
        return None
    clipped = (
        method != "unlimited" and len(log) > WINDOW and log[-WINDOW - 1][0] > ANCHOR
    )
    if clipped and method == "changes":
        return UNKNOWN
    retained = log[-WINDOW:] if clipped else log
    for t, changes in reversed(retained):
        if t <= ANCHOR:
            break
        if item in changes:
            before, after = changes[item]
            if before > cap >= after:
                return t
    return UNKNOWN if clipped else None


def add(result, block, lag):
    end = ANCHOR + lag
    result["groups"] += 1
    result["watches"] += len(block)
    cases = []
    for row in block:
        cap = row[0] * 95 // 100
        start = truth(row, cap, end)
        reentry = start is not None and row[ANCHOR] <= cap
        cases.append((cap, start, reentry))
        result["current_in_cap"] += row[end] <= cap
        result["current_starts"] += start is not None
        result["reentries"] += reentry

    log, peak, retained = events(block, end)
    total = sum(len(changed) for _, changed in log)
    for name, stats in result["catalog"].items():
        unlimited = name == "unlimited"
        stats["return_rows"] += total if unlimited else retained
        stats["peak_group_rows"] = max(
            stats["peak_group_rows"], total if unlimited else peak
        )
        for item, (cap, start, reentry) in enumerate(cases):
            answer = catalog_answer(log, item, cap, block[item][end], name)
            score(stats, answer, start, reentry)

    for limit in LIMITS:
        stats = result["peaks"][str(limit or "unlimited")]
        # Accumulate simultaneous sizes, not the sum of per-item peaks.
        sizes = [0] * (end + 1)
        for row, (cap, start, reentry) in zip(block, cases, strict=True):
            stack = Peaks(limit)
            highest = 0
            for t in range(end + 1):
                stack.push(row[t], t)
                n = len(stack.pairs)
                sizes[t] += n
                highest = max(highest, n)
            stats["peak_item_pairs"] = max(stats["peak_item_pairs"], highest)
            stats["items_cut"] += stack.cut >= 0
            score(stats, stack.query(cap, ANCHOR), start, reentry)
        stats["peak_group_pairs"] = max(stats["peak_group_pairs"], max(sizes))
        stats["return_pairs"] += sizes[-1]


def analyze(name):
    _, lags, source = prior.DATA[name]
    support, groups = prior.cohorts(source(), ANCHOR + 1 + max(lags))
    widths = {}
    for width in WIDTHS:
        rows = {str(lag): empty() for lag in LAGS[name]}
        for items in groups.values():
            for first in range(0, len(items) - width + 1, width):
                for lag in LAGS[name]:
                    add(rows[str(lag)], items[first : first + width], lag)
        widths[str(width)] = rows
    return {"support": support, "widths": widths}


def report():
    return {
        "credit": prior.CREDIT,
        "prior_sha256": prior.PIN,
        "plan_sha256": PLAN_SHA,
        "catalog_window": WINDOW,
        "panels": {name: analyze(name) for name in LAGS},
    }


def counts(obj, keys):
    require(set(obj) == set(keys))
    require(all(type(v) is int and v >= 0 for v in obj.values()))


def check_scores(row, methods, extra):
    """More storage or permission to use a valid tail cannot reduce coverage."""
    starts, reentries = row["current_starts"], row["reentries"]
    active = row["current_in_cap"]
    found = 0
    missed = reentries
    unknown = active
    for result in methods:
        counts(result, SCORE + extra)
        require(result["false_start"] == result["false_absence"] == 0)
        require(found <= result["exact_start"] <= starts)
        require(starts - result["exact_start"] <= result["unknown"] <= unknown)
        require(result["reentries_missed"] <= missed)
        require(
            reentries - result["reentries_missed"]
            <= result["exact_start"]
            <= starts - result["reentries_missed"]
        )
        found, missed, unknown = (
            result["exact_start"],
            result["reentries_missed"],
            result["unknown"],
        )
    require((found, missed, unknown) == (starts, 0, 0))


def check_row(row, width, previous):
    require(row.keys() == empty().keys())
    counts({k: row[k] for k in COUNTS}, COUNTS)
    for k in ("groups", "watches", "current_starts", "reentries"):
        require(row[k] == previous[k])
    watches = row["watches"]
    require(
        row["reentries"] <= row["current_starts"] <= row["current_in_cap"] <= watches
    )
    log, peaks = row["catalog"], row["peaks"]
    require(log.keys() == empty()["catalog"].keys())
    require(peaks.keys() == empty()["peaks"].keys())
    check_scores(row, [log[k] for k in CONTROLS], LOG)
    check_scores(row, [peaks[str(n or "unlimited")] for n in LIMITS], SPACE)
    for k in ("changes", "changes_tail"):
        require(all(log[k][key] == value for key, value in previous[k].items()))
        require(log[k]["peak_group_rows"] <= WINDOW * width)
    for k in LOG:
        require(log["changes"][k] == log["changes_tail"][k] <= log["unlimited"][k])
    lower = dict.fromkeys(SPACE, 0)
    lower["items_cut"] = watches
    for limit in LIMITS:
        method = peaks[str(limit or "unlimited")]
        item_max, group_max = method["peak_item_pairs"], method["peak_group_pairs"]
        require(1 <= item_max <= group_max <= width * item_max)
        require(watches <= method["return_pairs"] <= row["groups"] * group_max)
        require(method["unknown"] <= method["items_cut"] <= lower["items_cut"])
        require(all(lower[k] <= method[k] for k in SPACE if k != "items_cut"))
        if limit is None:
            require(method["items_cut"] == 0)
        else:
            require(item_max <= limit)
        lower = method


def validate(doc):
    old = prior.read()
    require(
        set(doc)
        == {"credit", "prior_sha256", "plan_sha256", "catalog_window", "panels"}
    )
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    require(doc["prior_sha256"] == prior.PIN and doc["credit"] == prior.CREDIT)
    require(doc["catalog_window"] == WINDOW == 32)
    require(doc["panels"].keys() == LAGS.keys())
    for name, panel in doc["panels"].items():
        previous = old["panels"][name]
        require(set(panel) == {"support", "widths"})
        require(panel["support"] == previous["support"])
        require(set(panel["widths"]) == set(map(str, WIDTHS)))
        for width, rows in panel["widths"].items():
            require(set(rows) == set(map(str, LAGS[name])))
            for lag, row in rows.items():
                check_row(row, int(width), previous["widths"][width][lag])
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(prior.canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(prior.canonical(report()) == prior.canonical(saved))
    for name, panel in saved["panels"].items():
        for width, rows in panel["widths"].items():
            for lag, row in rows.items():
                print(
                    name,
                    "width",
                    width,
                    "lag",
                    lag,
                    "starts",
                    row["current_starts"],
                    "exact with 1/2/4/8/32 pairs",
                    *(row["peaks"][str(n)]["exact_start"] for n in LIMITS[:-1]),
                )
