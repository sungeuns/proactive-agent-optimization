"""Create an offline comparison from the local checkout and display traces."""

import argparse
import json

from optional.woo.personal_reader import KEYS, profiles
from optional.woo.personal_trial import CASES, REPORT
from optional.woo.screen import decode, encode, inspect

from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/personal-report.tpl"
OUTPUT = ROOT / "docs/personal-report.ko.html"
COSTS = ROOT / "results/page-cost.json"


def person(t, k, profile):
    country, coupon, limit = profile
    record = t["screens"][k]
    cart = t["oracle"][country + "." + coupon]["cart"]
    total = cart["total"]
    eligible = k not in ("P13", "P14") and total <= limit
    frames = decode(record["frames"])
    series = encode(
        [
            (tick, ("exact" if v == str(total) else "wrong") if v.isdigit() else v)
            for tick, v in frames
        ]
    )
    score = inspect(series, start=4000, end=9000, eligible=eligible)
    order = t["applied"].get(k)
    if (
        record["total"] != total
        or record["eligible"] is not eligible
        or record["score"] != score
        or order
        and (order["key"] != k or order["cart"] != cart)
    ):
        raise ValueError("Inconsistent price, eligibility or display")
    spans = score["brackets"]
    return {
        "country": country,
        "coupon": cart["discount"],
        "shipping": cart["shipping"],
        "limit": limit,
        "total": total,
        "eligible": eligible,
        "guess": t["decision"]["estimates"].get(k),
        "duration": (order["to"] - order["from"]) if order else None,
        "observed": spans[0]["by"] - 4000 if spans else None,
        "samples": len(frames),
        "result": (
            "미상"
            if not score["coverage"]
            else "성공"
            if score["confirmed"]
            else {"quiet": "무표시", "miss": "누락"}.get(score["outcome"], "기타")
        ),
    }


def project(t):
    profiles_by_key = profiles(t["spec"][0] == "sparse")
    if set(t["screens"]) != set(KEYS) or set(t["decision"]["selected"]) != set(
        t["applied"]
    ):
        raise ValueError("Missing or unexpected participant")
    records = {k: person(t, k, profiles_by_key[k]) for k in KEYS}
    reads = [
        row
        for part in (t["prime"], t["reviewed"]["reads"], t["decision"]["reads"])
        for row in part.values()
    ]
    return {
        "public": len(reads),
        "private": len(t["applied"]),
        "bytes": sum(r["bytes"] for r in reads),
        "unchanged": sum(r["status"] == 304 for r in reads),
        "people": records,
        "hits": sum(r["result"] == "성공" for r in records.values()),
        "eligible": sum(r["eligible"] for r in records.values()),
        "unknown": sum(r["result"] == "미상" for r in records.values()),
        "other": sum(r["result"] == "기타" for r in records.values()),
    }


def panel(study):
    if (
        study["orders"] != 0
        or tuple(tuple(t["spec"]) for t in study["trials"]) != CASES
    ):
        raise ValueError("Check exercise order and unexpected orders")
    trials = {}
    for (case, method), trial in zip(CASES, study["trials"], strict=True):
        trials.setdefault(case, {})[method] = project(trial)
    return trials


def costs(study):
    expected = {
        f"{days}.{width}.p{p}.c{change}"
        for days in (1, 7, 28)
        for width in (1, 8, 32, 217)
        for p in (1, 10, 100)
        for change in (1, 10, 100)
    }
    data = study["scenarios"]
    if set(data) != expected or study["snapshots"] != 24:
        raise ValueError("Unexpected page experiment")
    return {
        k: [
            r["request_factor"],
            r["full_ratio"],
            r["best_ratio"],
            r["conditional_ratio"],
        ]
        for k, r in data.items()
    }


def payload():
    return {
        "trials": panel(json.loads(REPORT.read_bytes())),
        "costs": costs(json.loads(COSTS.read_bytes())),
    }


def generate():
    return render(TEMPLATE, "__PERSONAL__", payload())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    output = generate()
    if args.check:
        if OUTPUT.read_bytes() != output:
            raise SystemExit("Rebuild personal report")
    else:
        OUTPUT.write_bytes(output)
