"""Noncommercial replay of day-level expiry dispersion across local PromoFull files."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from tools.sale_times import require, unique

from . import windowcap_source as source

h = source.h
OUT = h.OUT.with_name("measured") / "lantern-latch-pulse-time-field.json"
PLAN = h.PLAN.with_name("lantern-latch-pulse-time-field-plan.ko.md")
PLAN_SHA = "a0acd0973b6f689229c013fce3d2b6f175a77675be50334c67604ecd1ca913fb"
PIN = "c525e71e170799a3e0edc575e39c2d8b15e780a0b154d4de177fb4fa4685bf7d"
LAGS = (1, 3, 7)
CREDIT = {
    "authors": "Open Israeli Supermarkets and erlichsefi",
    "source": "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024/versions/762",
    "license": "CC BY-NC-SA 3.0 IGO",
    "terms": "https://creativecommons.org/licenses/by-nc-sa/3.0/igo/",
    "changes": "Aggregated two chains' PromoFull releases 749 through 762 by branch and day. Noncommercial research only. No checkout or member information.",
}
FIELDS = (
    "groups",
    "slots",
    "mixed_dates",
    "part_expired",
    "all_expired",
    "first_batches",
    "first_checks",
    "first_valid",
    "item_batches",
    "item_checks",
    "item_valid",
    "split_batches",
    "split_checks",
    "split_valid",
)
STATUS = (
    "missing",
    "ambiguous_price",
    "ambiguous_end",
    "changed",
    "expired_same",
    "valid",
)
SUPPORT = ("outside", "no_day", "no_branch")
SUMMARY = (
    "days",
    "unreadable_or_inactive",
    "active",
    "ambiguous_price",
    "ambiguous_end",
    "selected",
    "branch_days",
    "mixed_branch_days",
    "distinct_date_sum",
    "spread_days_sum",
    "pairs",
    "mixed_pairs",
)


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metadata():
    require(digest(PLAN) == PLAN_SHA and digest(h.OUT) == source.MANIFEST)
    return {
        "plan": PLAN_SHA,
        "manifest": source.MANIFEST,
        "credit": CREDIT,
        "reader": digest(Path(source.__file__)),
    }


def pairs(n):
    return n * (n - 1) // 2


def eligible(snapshot, key):
    rates = snapshot.active.get(key)
    if not rates:
        return "missing"
    if len(rates) != 1:
        return "ambiguous_price"
    if len(snapshot.ends[key]) != 1:
        return "ambiguous_end"
    return "selected"


def cohort(day, snapshot, summary):
    grouped = defaultdict(dict)
    summary.update(
        days=1,
        active=len(snapshot.active),
        unreadable_or_inactive=len(snapshot.listed.keys() - snapshot.active.keys()),
    )
    for key, prices in snapshot.active.items():
        status = eligible(snapshot, key)
        summary[status] += 1
        if status == "selected":
            end, _ = next(iter(snapshot.ends[key]))
            require(end > day)
            grouped[key[0]][key] = next(iter(prices)), end
    for group in grouped.values():
        ends = Counter(end for _, end in group.values())
        summary.update(
            branch_days=1,
            mixed_branch_days=int(len(ends) > 1),
            distinct_date_sum=len(ends),
            spread_days_sum=(max(ends) - min(ends)).days,
            pairs=pairs(len(group)),
            mixed_pairs=pairs(len(group)) - sum(map(pairs, ends.values())),
        )
    return grouped


def result(status, original, key, day, follow):
    price, end = original
    code = eligible(follow, key)
    if code == "selected":
        current, _ = next(iter(follow.ends[key]))
        require(current > day)
        if price not in follow.active[key]:
            code = "changed"
        elif min(end, current) <= day:
            code = "expired_same"
        else:
            code = "valid"
    status[code] += 1
    return code == "valid"


def policy(ends, day, valid, two):
    """All unordered pairs, including repeated appearances of each product."""
    counts = Counter(ends)
    live = {e: c for e, c in counts.items() if e > day}
    n = len(ends)
    k = sum(live.values())
    require(n and 0 <= valid <= k)
    if two:
        groups = pairs(n)
        mixed = groups - sum(map(pairs, counts.values()))
        part = k * (n - k)
        expired = pairs(n - k)
        first = pairs(k)
        first_checks = k * (k - 1)
        first_valid = valid * (k - 1)
        joined = groups - expired
        split = joined + pairs(k) - sum(map(pairs, live.values()))
        checks = k * (n - 1)
        kept = valid * (n - 1)
    else:
        groups = 1
        mixed = int(len(counts) > 1)
        part = int(0 < k < n)
        expired = int(k == 0)
        first = int(n == k)
        first_checks = n * first
        first_valid = valid * first
        joined = int(k > 0)
        split = len(live)
        checks = k
        kept = valid
    return dict(
        zip(
            FIELDS,
            (
                groups,
                n * (n - 1) if two else n,
                mixed,
                part,
                expired,
                first,
                first_checks,
                first_valid,
                joined,
                checks,
                kept,
                split,
                checks,
                kept,
            ),
            strict=True,
        )
    )


def zeros(fields):
    return Counter(dict.fromkeys(fields, 0))


def analyze(data):
    summary = zeros(SUMMARY)
    cohorts = {day: cohort(day, snapshot, summary) for day, snapshot in data.items()}
    report = {}
    for lag in LAGS:
        status = zeros(STATUS + SUPPORT)
        branch = zeros(FIELDS)
        pair = zeros(FIELDS)
        for start, groups in cohorts.items():
            day = start + timedelta(days=lag)
            for location, originals in groups.items():
                if day not in data:
                    status["outside" if day > max(data) else "no_day"] += len(originals)
                    continue
                follow = data[day]
                if location not in follow.branches:
                    status["no_branch"] += len(originals)
                    continue
                valid = sum(
                    result(status, v, key, day, follow) for key, v in originals.items()
                )
                ends = [v[1] for v in originals.values()]
                branch.update(policy(ends, day, valid, False))
                pair.update(policy(ends, day, valid, True))
        report[str(lag)] = {"support": status, "branch": branch, "pairs": pair}
    return {"summary": summary, "returns": report}


def report():
    doc = metadata()
    doc["chains"] = {
        seller: analyze(source.load(h.FOLDER, seller)) for seller in h.SELLERS
    }
    return doc


def counts(stats, fields):
    require(
        set(stats) == set(fields)
        and all(type(v) is int and v >= 0 for v in stats.values())
    )


def check_policy(p, two):
    counts(p, FIELDS)
    g, n = p["groups"], p["slots"]
    require(g <= n and (not two or n == 2 * g))
    require(p["part_expired"] <= p["mixed_dates"] <= g)
    require(g == p["all_expired"] + p["part_expired"] + p["first_batches"])
    require(p["item_batches"] == g - p["all_expired"])
    require(p["first_batches"] <= p["first_checks"] <= n)
    require(p["first_valid"] <= p["first_checks"] <= p["item_checks"])
    require(p["item_batches"] <= p["split_batches"] <= p["item_checks"] <= n)
    require(p["first_valid"] <= p["item_valid"] <= p["item_checks"])
    require(
        p["split_checks"] == p["item_checks"] and p["split_valid"] == p["item_valid"]
    )
    require(p["item_valid"] - p["first_valid"] <= p["item_checks"] - p["first_checks"])
    if not p["part_expired"]:
        require(p["first_checks"] == p["item_checks"])
    if two:
        require(p["first_checks"] == 2 * p["first_batches"])
        require(p["item_checks"] == p["first_checks"] + p["part_expired"])
        require(
            p["split_batches"] - p["item_batches"]
            <= p["mixed_dates"] - p["part_expired"]
        )


def validate(doc):
    require(doc == metadata() | {"chains": doc["chains"]})
    require(set(doc["chains"]) == set(h.SELLERS))
    manifest = h.verify(json.loads(h.OUT.read_bytes()))["sellers"]
    for seller, data in doc["chains"].items():
        require(set(data) == {"summary", "returns"})
        s = data["summary"]
        counts(s, SUMMARY)
        require(
            s["days"] == len({r["day"] for r in manifest[seller]["files"].values()})
        )
        require(
            s["active"] == s["ambiguous_price"] + s["ambiguous_end"] + s["selected"]
        )
        require(s["mixed_branch_days"] <= s["spread_days_sum"])
        require(
            s["branch_days"] + s["mixed_branch_days"]
            <= s["distinct_date_sum"]
            <= s["selected"]
        )
        require(s["mixed_branch_days"] <= s["mixed_pairs"] <= s["pairs"])
        require(set(data["returns"]) == set(map(str, LAGS)))
        for row in data["returns"].values():
            require(set(row) == {"support", "branch", "pairs"})
            status = row["support"]
            counts(status, STATUS + SUPPORT)
            require(sum(status.values()) == s["selected"])
            a, b = row["branch"], row["pairs"]
            check_policy(a, False)
            check_policy(b, True)
            require(a["slots"] == sum(status[k] for k in STATUS))
            require(a["item_valid"] == status["valid"])
            require(status["expired_same"] <= a["slots"] - a["item_checks"])
            require(
                a["groups"] <= s["branch_days"]
                and a["mixed_dates"] <= s["mixed_branch_days"]
            )
            require(b["groups"] <= s["pairs"] and b["mixed_dates"] <= s["mixed_pairs"])
            require(
                a["item_valid"] - a["first_valid"] <= b["item_valid"] - b["first_valid"]
            )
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
    for name, data in saved["chains"].items():
        for lag, row in data["returns"].items():
            print(
                name,
                lag,
                "days",
                *(
                    f"{k} {row[k]['first_valid']}/{row[k]['item_valid']}"
                    for k in ("branch", "pairs")
                ),
            )
