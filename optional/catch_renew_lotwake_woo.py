"""Blind quantity probes and separate REST evaluation in a disposable WooCommerce."""

import json
import sys
import tempfile
from collections import Counter
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_renew_lotsync_hook as prior
from tools import offerwatch_renew_lotbell as lot

ROOT = Path(__file__).resolve().parents[1]
APP = Path(__file__).with_suffix(".php").resolve()
RESULT = ROOT / "results/measured/catch-renew-lotwake-woo.json"
RULES = (*prior.RULES, "q1", "s1", "not21", "order")
FAULTS = (
    "missing",
    "tech",
    "collision",
    "price",
    "stale",
    "id",
    "oversize",
    "partial",
    "wrong_line",
    "wrong_qty",
)
PLAN = (
    [[rule, "", True] for rule in prior.RULES]
    + [[rule, "", False] for rule in RULES]
    + [[rule, fault, False] for fault in FAULTS for rule in ("open", "q1")]
)


def need(x):
    if not x:
        raise ValueError("invalid LotWake probe dataset")


def run(reverse):
    need(type(reverse) is bool)
    from optional import catch_renew_clerk_live as lab
    from tests.test_catch_renew_rulebell_woo import SEED

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="w") as root:
        folder = Path(root) / "tmp"
        folder.mkdir()
        tmp = SimpleNamespace(
            TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                dir=folder, prefix=kw["prefix"]
            )
        )
        with (
            patch.object(lab.runtime, "tempfile", tmp),
            lab.store(Path(root)) as (_, call),
        ):

            def invoke(script):
                p = call("eval", script)
                if p.returncode or p.stderr:
                    raise RuntimeError("Local WooCommerce fixture failed")
                return p.stdout.strip()

            need(invoke(SEED) == b"ready")

            def sample(role, keys):
                extra = f"$plan={json.dumps(PLAN)};" if role == "setup" else ""
                return json.loads(
                    invoke(
                        f'$role="{role}";$reverse={json.dumps(reverse)};$keys={json.dumps(keys)};'
                        + extra
                        + f"require {json.dumps(str(APP))};"
                    )
                )

            versions = sample("setup", [])
            order = list(range(len(PLAN)))[:: -1 if reverse else 1]

            def series(role, keys):
                out = [None] * len(keys)
                for start in range(0, len(keys), 5):
                    subset = keys[start : start + 5]
                    for key, row in zip(subset, sample(role, subset), strict=True):
                        out[key] = row
                return out

            probes = series("probe", order)
            score = series("score", order[::-1])
            return {
                "versions": versions,
                "reverse": reverse,
                "probes": probes,
                "score": score,
            }


PIN = "a2a361cbd3b34f9814b5e004287d8e3f5fc7585eb9da9b5c96f04db939088ef9"
DENIAL = ["lw_quantity"]
ROUTE = {
    "oversize": "woocommerce_rest_product_partially_out_of_stock",
    "id": "woocommerce_rest_cart_invalid_product",
}


def exact(pair, reverse, raw, *, origin=True):
    """Check a complete probe only. No rule, plan key, evaluation cart or shopper data."""
    if type(pair) is not str or pair not in lot.PAIRS or type(reverse) is not bool:
        return False
    if type(raw) is not dict or set(raw) != {
        "lines",
        "sum",
        "codes",
        "messages",
        "current",
        "verified",
    }:
        return False
    lines = raw["lines"]
    if type(lines) is not list or len(lines) != 2:
        return False
    for i, (sku, count) in enumerate(zip(prior.SKUS, pair, strict=True)):
        row = lines[1 - i if reverse else i]
        if (
            type(row) is not list
            or len(row) != 3
            or type(row[1]) is not int
            or type(row[2]) is not int
        ):
            return False
        if row != [sku, int(count), 96000]:
            return False
    return (
        raw["current"] is True
        and type(raw["sum"]) is int
        and raw["sum"] == sum(map(int, pair)) * 96000
        and raw["codes"] == DENIAL
        and type(raw["messages"]) is int
        and raw["messages"] == 1
        and (not origin or raw["verified"] is True)
    )


def decisions(pair, reverse, first, second):
    codes = first.get("codes", []) if first else []
    single = exact(pair, reverse, first)
    return {
        "abstain": False,
        "any_failure": not first or "route" in first or bool(codes),
        "code": "lw_quantity" in codes,
        "complete": exact(pair, reverse, first, origin=False),
        "single": single,
        "both": single and exact(pair, not reverse, second),
    }


def denied(rule, a, b, reverse):
    """Independent cart consistency check. Never called by the classifier."""
    if rule == "q1":
        return a > 1
    if rule == "s1":
        return b > 1
    if rule == "not21":
        return (a, b) == (2, 1)
    if rule == "order":
        return bool(a and b and not reverse)
    if a and b:
        return f"{a}{b}" not in prior.MENUS[rule]
    n = a + b
    return (
        n
        not in {
            "open": (1, 2, 3, 4),
            "cap3": (1, 2, 3),
            "min3": (3, 4),
            "even": (2, 4),
            "triple": (3,),
            "four": (4,),
            "each2": (2,),
            "each1": (1,),
        }[rule]
    )


def check_score(rule, pair, probe_reverse, score):
    a, b = map(int, pair)
    reverse = not probe_reverse
    stopped = denied(rule, a, b, reverse)
    incomplete = denied(rule, 0 if reverse else a, b if reverse else 0, reverse)
    need(
        score
        == {
            "amount": 96000 * (a + b),
            "errors": DENIAL if stopped else [],
            "partial": DENIAL if incomplete else [],
        }
    )


def check_probe(rule, fault, pair, reverse, response):
    need(
        set(response) == {"raw", "us", "adds"}
        and type(response["us"]) is int
        and response["us"] > 0
    )
    n = 1 if fault == "partial" or (fault in ROUTE and not reverse) else 2
    need(type(response["adds"]) is int and response["adds"] == n)
    raw = response["raw"]
    if fault in ROUTE:
        need(raw == {"route": ROUTE[fault]})
        return
    if fault == "missing":
        need(raw is None)
        return
    a, b = map(int, pair)
    if fault == "partial":
        b = 0
    elif fault == "wrong_qty":
        a = 3 - a
    elif fault == "wrong_line":
        a, b = a + b, 0
    lines = [["OW-Q", a, 96000]] + ([["OW-S", b, 96000]] if b else [])
    stop = denied(rule, a, b, reverse)
    codes = DENIAL.copy() if stop else []
    if fault == "tech":
        codes.append("lw_internal")
    if fault == "collision" and not stop:
        codes.append("lw_quantity")
    need(
        raw
        == {
            "lines": lines[::-1] if reverse else lines,
            "sum": (a + b) * 96000 + int(fault == "price"),
            "current": fault != "stale",
            "messages": int(stop) + int(fault in ("collision", "tech")),
            "codes": codes,
            "verified": stop and fault != "collision",
        }
    )


def compare(stats, decisions, actual):
    stats["cases"] += 1
    stats["denied"] += actual
    for label, mark in decisions.items():
        stats[label + "_hit"] += mark and actual
        stats[label + "_false"] += mark and not actual
        stats[label + "_miss"] += not mark and actual


def costs(batches):
    timings = sorted(sum(t["us"] for t in group) for group in batches)
    return {
        "probes": sum(len(g) for g in batches),
        "adds": sum(t["adds"] for group in batches for t in group),
        "sum_us": sum(timings),
        "median_us": timings[(len(timings) - 1) // 2],
        "p95_us": timings[(95 * len(timings) - 1) // 100],
    }


def analyze(data):
    need(set(data) == {"plan", "shops"} and data["plan"] == PLAN)
    report = {
        k: Counter()
        for k in (
            "all_unknown",
            "known",
            "stable",
            "order",
            "faults",
            "q1_s1",
            "focus_21",
            "same_order",
            "stable_21",
        )
    }
    raw = []
    first = []
    selective = []
    interim = 0
    fault_table = {f: Counter() for f in FAULTS}
    for reverse, shop in zip((False, True), data["shops"], strict=True):
        need(set(shop) == {"reverse", "versions", "probes", "score"})
        need(shop["reverse"] is reverse and shop["versions"][:2] == ["7.2", "11.4.1"])
        for index, ((rule, fault, known), probe, evaluation) in enumerate(
            zip(PLAN, shop["probes"], shop["score"], strict=True)
        ):
            need(set(probe) == {"tests", "fields"})
            fields = probe["fields"]
            need(fields == (prior.RULES[rule] if known else None))
            need(len(probe["tests"]) == (0 if known else 4))
            for i, (pair, score) in enumerate(zip(lot.PAIRS, evaluation, strict=True)):
                if known:
                    marks = {"structured": not lot.permits(fields, *map(int, pair))}
                else:
                    left, right = probe["tests"][i]
                    marks = decisions(pair, reverse, left["raw"], right["raw"])
                    check_probe(rule, fault, pair, reverse, left)
                    check_probe(rule, fault, pair, not reverse, right)
                    raw.append((left, right))
                    first.append((left,))
                    selective.append((left, right) if marks["single"] else (left,))
                check_score(rule, pair, reverse, score)
                actual = bool(score["errors"])
                interim += bool(score["partial"]) and not actual
                if known:
                    compare(report["known"], marks, actual)
                    continue
                compare(report["all_unknown"], marks, actual)
                # Other installation held out the same cart order as the first probe.
                same = data["shops"][int(not reverse)]["score"][index][i]
                compare(report["same_order"], marks, bool(same["errors"]))
                group = "faults" if fault else "order" if rule == "order" else "stable"
                compare(report[group], marks, actual)
                if fault:
                    compare(fault_table[fault], marks, actual)
                if group == "stable" and rule in ("q1", "s1"):
                    compare(report["q1_s1"], marks, actual)
                if pair == "21":
                    compare(report["focus_21"], marks, actual)
                    if group == "stable":
                        compare(report["stable_21"], marks, actual)
    report["faults_by_type"] = fault_table
    report["partial_error_final_pass"] = interim
    report["costs"] = {
        "one": costs(first),
        "adaptive": costs(selective),
        "all": costs(raw),
    }
    return report


def frozen():
    raw = RESULT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"]):
        sys.exit("usage: python3 -B -S -m optional.catch_renew_lotwake_woo [--live]")
    data = (
        {"plan": PLAN, "shops": [run(x) for x in [False, True]]}
        if sys.argv[1:]
        else frozen()
    )
    print(json.dumps(analyze(data), sort_keys=True, indent=2))
