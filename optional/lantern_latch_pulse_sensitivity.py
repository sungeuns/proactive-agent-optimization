"""One-based replay of seller concentration, cap and pause sensitivity on surveyed prices."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict

from tools import lantern_latch_pulse_audit as audit
from tools.sale_times import require, unique

from . import lantern_latch_pulse_pair_field as pairs
from . import lantern_latch_pulse_quiet_field as panel

OUT = panel.OUT.with_name("lantern-latch-pulse-sensitivity.json")
PLAN = panel.PLAN.with_name("lantern-latch-pulse-sensitivity-plan.ko.md")
PLAN_SHA = "ff538b5bf2e9ab422dd89dce8a31467870345df77e93140347834fba95251f28"
PIN = "315f71e7b142b045ec6c76ca16937312e54da7a7efe4e89e3682a7c676009cb1"
ANCHOR = 15
LAGS = (32, 60, 66)
PERCENTS = (90, 95, 99)
METHODS = ("recent8", "peaks8", "peaks32")
SAMPLE = ("watches", "zero_cap", "starts", "recent8_only", "peaks8_only")
SCORES = tuple(
    f"{method}_{k}" for method in METHODS for k in ("missed", "unknown", "wrong")
)
SELLERS = (
    "sellers",
    "sellers_with_starts",
    "improved",
    "worse",
    "largest_gain",
    "without_top_recent8_missed",
    "without_top_peaks8_missed",
)
CREDIT = {
    **panel.CREDIT["pricecatcher"],
    "license": panel.CREDIT["license"],
    "changes": "Selected 81 observed positive prices per qualifying seller and item. Aggregated simulated price threshold crossings; no delivery outcomes.",
}


def recent(row, end, cap):
    """Scan the newest eight consecutive runs directly, using one-based positions."""
    if row[end - 1] > cap:
        return None
    runs = 1
    for pos in range(end - 1, ANCHOR - 1, -1):
        if row[pos - 1] == row[pos]:
            continue
        runs += 1
        if runs > 8:
            return audit.UNKNOWN
        if row[pos - 1] > cap:
            return pos + 1
    return None


def truth(row, end, cap):
    start = None
    for i in range(ANCHOR, end):
        if row[i] > cap:
            start = None
        elif row[i - 1] > cap:
            start = i + 1
    return start


def observe(stats, row, end, cap, short, long):
    stats["watches"] += 1
    if cap == 0:
        stats["zero_cap"] += 1
        return
    start = truth(row, end, cap)
    stats["starts"] += start is not None
    answers = (recent(row, end, cap), short.query(cap, ANCHOR), long.query(cap, ANCHOR))
    for method, answer in zip(METHODS, answers, strict=True):
        stats[method + "_missed"] += start is not None and answer != start
        stats[method + "_unknown"] += answer == audit.UNKNOWN
        stats[method + "_wrong"] += answer not in (audit.UNKNOWN, start)
    if start is not None:
        a, b, _ = answers
        stats["recent8_only"] += a == start and b != start
        stats["peaks8_only"] += a != start and b == start


def gain(seller):
    return seller["recent8_missed"] - seller["peaks8_missed"]


def combine(shops):
    totals = Counter(dict.fromkeys(SAMPLE + SCORES, 0))
    for stats in shops:
        totals.update(stats)
    top = max(shops, key=lambda s: (gain(s), -s["peaks8_missed"]))
    return dict(totals) | {
        "sellers": len(shops),
        "sellers_with_starts": sum(s["starts"] > 0 for s in shops),
        "improved": sum(gain(s) > 0 for s in shops),
        "worse": sum(gain(s) < 0 for s in shops),
        "largest_gain": gain(top),
        "without_top_recent8_missed": totals["recent8_missed"] - top["recent8_missed"],
        "without_top_peaks8_missed": totals["peaks8_missed"] - top["peaks8_missed"],
    }


def analyze(groups):
    cases = {(p, lag): defaultdict(Counter) for p in PERCENTS for lag in LAGS}
    for (shop, _), items in groups.items():
        for row in items:
            short, long = audit.Peaks(8), audit.Peaks(32)
            for t, x in enumerate(row, 1):
                short.push(x, t)
                long.push(x, t)
                lag = t - ANCHOR
                if lag in LAGS:
                    for p in PERCENTS:
                        observe(
                            cases[p, lag][shop], row, t, row[0] * p // 100, short, long
                        )
    return {
        str(p): {str(lag): combine(cases[p, lag].values()) for lag in LAGS}
        for p in PERCENTS
    }


def report():
    support, groups = panel.cohorts(panel.DATA["pricecatcher"][2](), ANCHOR + max(LAGS))
    return {
        "credit": CREDIT,
        "plan_sha256": PLAN_SHA,
        "pairs_sha256": pairs.PIN,
        "last_confirmed": ANCHOR,
        "support": support,
        "cases": analyze(groups),
    }


def check_case(row, watches, sellers):
    require(set(row) == set(SAMPLE + SCORES + SELLERS))
    require(all(type(v) is int and v >= 0 for v in row.values()))
    require(row["watches"] == watches and row["sellers"] == sellers)
    require(row["starts"] + row["zero_cap"] <= watches)
    for m in METHODS:
        require(row[m + "_wrong"] == 0)
        require(row[m + "_missed"] <= row["starts"])
        require(row[m + "_missed"] <= row[m + "_unknown"] <= watches - row["zero_cap"])
    require(row["peaks32_missed"] <= row["peaks8_missed"])
    require(row["peaks32_unknown"] <= row["peaks8_unknown"])
    require(row["peaks8_only"] <= row["recent8_missed"])
    require(row["recent8_only"] <= row["peaks8_missed"])
    require(gain(row) == row["peaks8_only"] - row["recent8_only"])
    require(
        row["improved"] + row["worse"]
        <= row["sellers_with_starts"]
        <= min(sellers, row["starts"])
    )
    require(row["improved"] <= row["peaks8_only"])
    require(row["worse"] <= row["recent8_only"])
    require(row["largest_gain"] <= row["peaks8_only"])
    require(gain(row) <= row["largest_gain"] * row["improved"])
    left, right = row["without_top_recent8_missed"], row["without_top_peaks8_missed"]
    require(left <= row["recent8_missed"] and right <= row["peaks8_missed"])
    require(left - right == gain(row) - row["largest_gain"])


def validate(doc):
    require(
        set(doc)
        == {
            "credit",
            "plan_sha256",
            "pairs_sha256",
            "last_confirmed",
            "support",
            "cases",
        }
    )
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    require(doc["pairs_sha256"] == pairs.PIN and doc["credit"] == CREDIT)
    require(doc["last_confirmed"] == ANCHOR == panel.ANCHOR + 1)
    old = pairs.read()["panels"]["pricecatcher"]
    require(doc["support"] == old["support"])
    cases = doc["cases"]
    require(set(cases) == set(map(str, PERCENTS)))
    base = cases["95"]["60"]
    for lags in cases.values():
        require(set(lags) == set(map(str, LAGS)))
        for row in lags.values():
            check_case(row, old["support"]["selected_watches"], base["sellers"])
    # Match the prior zero-based implementation at its original setting.
    ref = old["widths"]["1"]["60"]
    require(base["starts"] == ref["current_starts"])
    for method, k, key in (
        ("recent8", "8", "recent"),
        ("peaks8", "8", "peaks"),
        ("peaks32", "32", "peaks"),
    ):
        expected = ref["limits"][k][key]
        require(base[method + "_missed"] == base["starts"] - expected["exact_start"])
        require(base[method + "_unknown"] == expected["unknown"])
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(panel.canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(panel.canonical(report()) == panel.canonical(saved))
    for p, rows in saved["cases"].items():
        for lag, r in rows.items():
            print(
                p,
                lag,
                "starts",
                r["starts"],
                "missed recent8/peaks8/peaks32",
                *(r[m + "_missed"] for m in METHODS),
                "improved sellers",
                f"{r['improved']}/{r['sellers']}",
                "largest gain",
                r["largest_gain"],
                "missed without top seller",
                r["without_top_recent8_missed"],
                r["without_top_peaks8_missed"],
            )
