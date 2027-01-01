"""Compare recent distinct runs and suffix maxima with the same per-item pair cap."""

import argparse
import hashlib
import json

from tools.sale_times import require, unique

from . import lantern_latch_pulse_peaks_field as peaks

OUT = peaks.OUT.with_name("lantern-latch-pulse-pair-field.json")
PLAN = peaks.PLAN.with_name("lantern-latch-pulse-pair-field-plan.ko.md")
PLAN_SHA = "90f202aef46f36afdf39a8459edbcff9f69d209b9da7d52bd1a64c0435d979eb"
PIN = "3d5bb2adf0f764e099b05785928af329a50535d9960bacc3d258e344d1cd1e9f"
LIMITS = (2, 4, 8, 32, None)
ANCHOR = peaks.ANCHOR
METHODS = ("recent", "peaks")
PAIRED = ("both", "recent_only", "peaks_only", "neither")
EXTRA = ("unknown_start", "return_pairs", "return_bytes", "items_cut")
SCORE = peaks.SCORE + EXTRA
canonical = peaks.prior.canonical


class Recent(peaks.Peaks):
    """Use the same lookup rule as suffix maxima, retaining the last K price runs."""

    def push(self, price, t):
        if self.pairs and self.pairs[-1][0] == price:
            self.pairs[-1] = (price, t)
            return
        self.pairs.append((price, t))
        if self.limit is not None and len(self.pairs) > self.limit:
            _, self.cut = self.pairs.pop(0)


def size(state):
    """One cut index and the price/position pairs, without SKU or common envelope."""
    return len(
        json.dumps([state.cut, state.pairs], separators=(",", ":")).encode("utf-8")
    )


def empty():
    return dict.fromkeys((*peaks.COUNTS, "snapshot_found"), 0) | {
        "limits": {
            str(k or "unlimited"): dict.fromkeys(PAIRED, 0)
            | {method: dict.fromkeys(SCORE, 0) for method in METHODS}
            for k in LIMITS
        }
    }


def observe(stats, state, cap, truth, reentry):
    result = state.query(cap, ANCHOR)
    peaks.score(stats, result, truth, reentry)
    stats["unknown_start"] += result == peaks.UNKNOWN and truth is not None
    stats["return_pairs"] += len(state.pairs)
    stats["return_bytes"] += size(state)
    stats["items_cut"] += state.cut >= 0
    return result


def add(row, block, lag):
    end = ANCHOR + lag
    row["groups"] += 1
    row["watches"] += len(block)
    for path in block:
        cap = path[0] * 95 // 100
        start = peaks.truth(path, cap, end)
        reentry = start is not None and path[ANCHOR] <= cap
        row["current_in_cap"] += path[end] <= cap
        row["current_starts"] += start is not None
        row["reentries"] += reentry
        row["snapshot_found"] += path[ANCHOR] > cap >= path[end]
        for k in LIMITS:
            stats = row["limits"][str(k or "unlimited")]
            recent, stack = Recent(k), peaks.Peaks(k)
            for t in range(end + 1):
                recent.push(path[t], t)
                stack.push(path[t], t)
            a = observe(stats["recent"], recent, cap, start, reentry)
            b = observe(stats["peaks"], stack, cap, start, reentry)
            if start is not None:
                left, right = a == start, b == start
                if left and right:
                    stats["both"] += 1
                elif left:
                    stats["recent_only"] += 1
                elif right:
                    stats["peaks_only"] += 1
                else:
                    stats["neither"] += 1


def analyze(name):
    _, lags, source = peaks.prior.DATA[name]
    support, groups = peaks.prior.cohorts(source(), ANCHOR + 1 + max(lags))
    widths = {}
    for width in peaks.WIDTHS:
        rows = {str(lag): empty() for lag in peaks.LAGS[name]}
        for items in groups.values():
            for first in range(0, len(items) - width + 1, width):
                for lag in peaks.LAGS[name]:
                    add(rows[str(lag)], items[first : first + width], lag)
        widths[str(width)] = rows
    return {"support": support, "widths": widths}


def report():
    return {
        "credit": peaks.prior.CREDIT,
        "plan_sha256": PLAN_SHA,
        "peaks_sha256": peaks.PIN,
        "panels": {name: analyze(name) for name in peaks.LAGS},
    }


def check_row(row, ref, lag):
    require(row.keys() == empty().keys())
    for key in peaks.COUNTS:
        require(type(row[key]) is int and row[key] == ref[key])
    starts, reentries, watches = row["current_starts"], row["reentries"], row["watches"]
    require(
        type(row["snapshot_found"]) is int
        and row["snapshot_found"] == starts - reentries
    )
    limits = row["limits"]
    require(limits.keys() == empty()["limits"].keys())
    for name in METHODS:
        ordered = [limits[str(k or "unlimited")][name] for k in LIMITS]
        peaks.check_scores(row, ordered, EXTRA)
        previous = {"items_cut": watches, "return_pairs": watches}
        for k in LIMITS:
            key = str(k or "unlimited")
            result = limits[key][name]
            require(result["exact_start"] + result["unknown_start"] == starts)
            require(result["reentries_missed"] <= result["unknown_start"])
            require(
                result["unknown"] - result["unknown_start"]
                <= row["current_in_cap"] - starts
            )
            require(result["unknown"] <= result["items_cut"] <= previous["items_cut"])
            pairs = result["return_pairs"]
            require(
                previous["return_pairs"] <= pairs <= watches * (k or ANCHOR + lag + 1)
            )
            require(
                6 * pairs + 5 * watches
                <= result["return_bytes"]
                <= 24 * pairs + 7 * watches
            )
            if name == "peaks":
                require(
                    all(
                        result[m] == val
                        for m, val in ref["peaks"][key].items()
                        if m in SCORE
                    )
                )
            if k is None:
                require(result["items_cut"] == 0)
            previous = result
    for stats in limits.values():
        require(set(stats) == set(PAIRED + METHODS))
        peaks.counts({k: stats[k] for k in PAIRED}, PAIRED)
        require(sum(stats[k] for k in PAIRED) == starts)
        for name in METHODS:
            require(stats[name]["exact_start"] == stats["both"] + stats[name + "_only"])


def validate(doc):
    ref = peaks.read()
    require(set(doc) == {"credit", "plan_sha256", "peaks_sha256", "panels"})
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    require(doc["peaks_sha256"] == peaks.PIN and doc["credit"] == ref["credit"])
    require(doc["panels"].keys() == ref["panels"].keys())
    for name, panel in doc["panels"].items():
        old = ref["panels"][name]
        require(
            set(panel) == {"support", "widths"} and panel["support"] == old["support"]
        )
        require(panel["widths"].keys() == old["widths"].keys())
        for width, rows in panel["widths"].items():
            prior = old["widths"][width]
            require(rows.keys() == prior.keys())
            for lag, row in rows.items():
                check_row(row, prior[lag], int(lag))
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(canonical(report()) == canonical(saved))
    print(
        "K recent / peaks: (exact_start, reentries_missed, return_pairs, return_bytes)"
    )
    for name, panel in saved["panels"].items():
        for width, rows in panel["widths"].items():
            for lag in sorted(rows, key=int):
                row = rows[lag]
                print(
                    name,
                    width,
                    lag,
                    "starts",
                    row["current_starts"],
                    "reentries",
                    row["reentries"],
                )
                for k in LIMITS:
                    key = str(k or "unlimited")
                    stats = row["limits"][key]
                    print(
                        key,
                        *(
                            str(
                                (
                                    stats[n]["exact_start"],
                                    stats[n]["reentries_missed"],
                                    stats[n]["return_pairs"],
                                    stats[n]["return_bytes"],
                                )
                            )
                            for n in METHODS
                        ),
                    )
