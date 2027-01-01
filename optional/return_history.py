"""Replicate the paired end-date replay on preselected retailer snapshots."""

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import change_history as c

OUT = c.OUT.with_name("return-history.json")
PLAN = OUT.parents[1] / "research/return-history-plan.ko.md"
PLAN_SHA = "bf550d70bfe78f4b033e2843b67d83029965e4703a934e3bbaa2a2f1d7b33d20"
TRIPLET = (675, 681, 682)
FILES = {
    "citymarketkiryatgat": "city_market_kiryatgat",
    "citymarketshops": "city_market_shops",
    "hetcohennewsource": "het_cohen_new_source",
    "kingstore": "king_store",
    "meshnatyosef2": "meshmat_yosef_2",
}
# Failures are retained even though they cannot contribute an outcome.
UNAVAILABLE = {
    key: ["http_404"] * 6
    if key == "hetcohennewsource"
    else ["available"] * 3
    + (
        ["over_32mb"] * 3
        if key == "citymarketshops"
        else ["available", "available", "http_404"]
    )
    for key in FILES
}
SHA = {
    "citymarketkiryatgat-675.csv": "9a763eadb2e2306c36d0639610c8f80df433361d952016f301782cf328467e71",
    "citymarketkiryatgat-681.csv": "d13af44dfea616fbebfc493ddd7812dacf413f6c15510584cb5557ac32e3f7b0",
    "citymarketkiryatgat-682.csv": "8b61adf4ff317e41554d3bbbbc2bf6f1288d62169f58c235c5297907bf63a33d",
    "citymarketkiryatgat-689.csv": "2064d6b6ae1a0425f429380b97a747504dfe76ffbdc26e429ccc26e1dba4a0e5",
    "citymarketkiryatgat-695.csv": "2544ab4453360632ff4a85087ef4530f6e63bd3255da9f3d52cb4899f0e1e95f",
    "citymarketshops-675.csv": "557794375193a4df3aecf209590356332efc44bcd857be1a03cde0425b92bfea",
    "citymarketshops-681.csv": "79d56be6fbc429dd0a70b3c903ad800634cb0c42114c1ba80e0d062f5db2964c",
    "citymarketshops-682.csv": "c86c35d689ccf51a538437c4471da6d7220f4e77b1dfef509683c33b8563299d",
    "kingstore-675.csv": "ed5c1bbf8d43b2bb9db601e4b65df54c4a9d9d912e4979e4a9a1805cb8162aa3",
    "kingstore-681.csv": "b69851857eadc58dfa3beb1e570e03112bf0d461fbd39ae7bfb9707d95b7b461",
    "kingstore-682.csv": "2986684fdedf6a2266c4bbd8b012e93b661cb5ebbe16fc43fabadda48680a0c8",
    "kingstore-689.csv": "07280cfea579930fefedb4f1afb0f8266802865b4ee41aca1cd2f8ae0d7d77b5",
    "kingstore-695.csv": "0a49c397ef1c9a99bba35c8317c98ef65d3b3e6a8e54786eaa6306923a9a7aba",
    "meshnatyosef2-675.csv": "5fc5dfd1f950b7047dad979ce17970ad43fd880963e8af37fc335adc7934f822",
    "meshnatyosef2-681.csv": "aa711bd4f6028607fa5588892847ebe6999a77b9082bd651c748eb2b5714557f",
    "meshnatyosef2-682.csv": "146c3a6cd2b55df7ac9718b1d8f95cdad013bbd4f1d2ad4e997ddac72e78fd42",
    "meshnatyosef2-689.csv": "2577c7f654e33667e12862b2c0602e66ed0b3e2ab6dfb32353f4b312c72a7608",
    "meshnatyosef2-695.csv": "23a635048364eb1654b128227d7bfc6fb5d1d89e7a54002ed635e0aec78cf506",
}
PATTERN = re.compile(r"PromoFull(\d+)-(?:\d+-)?(\d+)-(20\d{6})-?\d{4,6}(?:\.gz)?\.xml")


@dataclass
class Snapshot:
    day: date
    rows: int = 0
    offers: dict = field(default_factory=dict)
    blocked: set = field(default_factory=set)
    reasons: Counter = field(default_factory=Counter)
    blank_rate: dict = field(default_factory=dict)
    prices: dict = field(default_factory=dict)
    top_rates: Counter = field(default_factory=Counter)


def prices(raw):
    """Diagnostic only. Require one positive numeric amount per item and rule."""
    try:
        body = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(body, dict):
        return {}
    group = body.get("group", body)
    if not isinstance(group, dict):
        return {}
    container = group.get("promotionitems", group)
    if not isinstance(container, dict):
        return {}
    items = container.get("promotionitem", [])
    if not isinstance(items, list):
        items = [items]
    parsed = {}
    for item in items:
        if not isinstance(item, dict):
            return {}
        columns = (
            "itemcode",
            "itemtype",
            "rewardtype",
            "minqty",
            "maxqty",
            "bisweighted",
        )
        key = tuple(item.get(col, "") for col in columns)
        amount = item.get("discountedprice", "")
        if (
            not isinstance(amount, str)
            or not all(isinstance(field_value, str) for field_value in key)
            or not key[0].isdecimal()
            or not re.fullmatch(r"\d+(?:\.\d+)?", amount)
            or Decimal(amount) <= 0
            or key in parsed
        ):
            return {}
        parsed[key] = Decimal(amount)
    return parsed


def decode(row, snap, filename):
    snap.rows += 1
    chain, branch = row["chainid"], row["storeid"]
    if (chain, branch) != filename.group(1, 2) or not chain.strip("0"):
        snap.reasons["uncertain_branch"] += 1
        return
    key = (chain, branch, row["promotionid"])
    c.require(key[2].isdecimal())
    items = row.get("groups", row.get("promotionitems", ""))
    if not re.search(r'"itemcode": "[0-9]+"', items):
        snap.blocked.add(key)
        snap.reasons["missing_item"] += 1
        return
    if "promotionstartdatetime" in row:
        start = row["promotionstartdatetime"]
        end = row.pop("promotionenddatetime")
        c.require(start[10:] == end[10:] == "T00:00:00.000")
    else:
        start = row["promotionstartdate"]
        end = row.pop("promotionenddate")
    if not start.startswith("20") or not end.startswith("20"):
        snap.blocked.add(key)
        snap.reasons["invalid_calendar"] += 1
        return
    row.pop("promotionupdatedate", None)
    updated = row.pop("promotionupdatetime", "")
    if updated.startswith("20"):
        c.require(date.fromisoformat(updated[:10]) <= snap.day)
    terms = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).digest()
    offer = c.Offer(date.fromisoformat(start[:10]), date.fromisoformat(end[:10]), terms)
    if key in snap.offers:
        if snap.offers[key] != offer:
            snap.blocked.add(key)
            snap.reasons["conflict"] += 1
        else:
            snap.reasons["duplicate"] += 1
    else:
        snap.offers[key] = offer
        snap.prices[key] = prices(items)
        snap.top_rates[
            "missing"
            if "discountrate" not in row
            else "empty"
            if row["discountrate"] == "''"
            else "populated"
        ] += 1
        # Post-hoc sensitivity: never drop nonblank rates or nested item fields.
        if row.get("discountrate") == "''":
            del row["discountrate"]
            digest = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).digest()
            snap.blank_rate[key] = c.Offer(offer.start, offer.end, digest)


def latest(path):
    days = {}
    previous = csv.field_size_limit(32_000_000)
    try:
        with path.open(encoding="utf8", newline="") as stream:
            for total, row in enumerate(c.restore(csv.DictReader(stream)), 1):
                match = PATTERN.fullmatch(row.pop("file_name"))
                c.require(match)
                day = date.fromisoformat(match[3])
                if day not in days:
                    days[day] = Snapshot(day)
                decode(row, days[day], match)
    finally:
        csv.field_size_limit(previous)
    snap = days[max(days)]
    return snap, {
        "day": str(snap.day),
        "archive_rows": total,
        "latest_day_rows": snap.rows,
        "excluded_or_repeated_rows": snap.reasons,
        "blocked_keys": len(snap.blocked),
        "branches": len({k[:2] for k in snap.offers}),
        "top_rate_keys": snap.top_rates,
    }


def score(first, middle, final, normalize=False):
    c.require(first.day < middle.day < final.day)
    sequence = first, middle, final
    branches = set.intersection(*({k[:2] for k in s.offers} for s in sequence))
    c.require(branches)
    # Restrict the replay to comparable keys. Keep *all* input rows in scan costs.
    blocked = set.union(*(s.blocked for s in sequence))
    a, b, z = [
        {
            k: s.blank_rate.get(k, v) if normalize else v
            for k, v in s.offers.items()
            if k[:2] in branches and k not in blocked
        }
        for s in sequence
    ]
    criteria = Counter()
    complete, last = Counter(), Counter()
    all_keys = c.published_delta(a, z, complete)
    recent = c.published_delta(b, z, last)
    modes = {
        (n, inc): Counter(gained=0, lost=0, missed_gained=0, missed_lost=0)
        for n in c.LEADS
        for inc in (False, True)
    }
    changed_campaigns = set()
    campaigns = set()
    price_changes = Counter()
    moves = Counter()
    for key, old in a.items():
        if not old.start <= first.day < final.day < old.end:
            continue
        for stat, updates in ((complete, all_keys), (last, recent)):
            stat["checks"] += int(key in updates)
        new = z.get(key)
        reason = c.reason(old, new)
        criteria[reason] += 1
        if reason == "different_terms":
            left, right = first.prices.get(key, {}), final.prices.get(key, {})
            overlap = left.keys() & right.keys()
            if overlap:
                price_changes["any_shared_rules"] += 1
                lower = any(left[k] > right[k] for k in overlap)
                higher = any(left[k] < right[k] for k in overlap)
                if lower or higher:
                    price_changes["any_shared_price_change"] += 1
                    direction = (
                        "mixed" if lower and higher else "lower" if lower else "higher"
                    )
                    price_changes[direction] += 1
                    if key not in recent:
                        price_changes["any_shared_missed"] += 1
                        price_changes["missed_" + direction] += 1
            if left and left.keys() == right.keys():
                price_changes["same_item_rules"] += 1
                if left != right:
                    price_changes["changed_price"] += 1
                    if key not in recent:
                        price_changes["missed_changed_price"] += 1
        if reason not in ("shorter", "longer", "same"):
            continue
        campaign = key[0], key[2], old.start
        campaigns.add(campaign)
        if reason == "same":
            continue
        c.require(key in all_keys)
        moves[f"{old.end}/{new.end}"] += 1
        changed_campaigns.add(campaign)
        for (n, inc), total in modes.items():
            before = c.enough(old.end, final.day, n, inc)
            after = c.enough(new.end, final.day, n, inc)
            if before != after:
                kind = "gained" if after else "lost"
                total[kind] += 1
                if key not in recent:
                    total["missed_" + kind] += 1
    for snap, total in ((first, complete), (middle, last)):
        total["full_scan_rows"] = snap.rows + final.rows
    return {
        "common_branches": len(branches),
        "blocked_keys_union": len(blocked),
        "all_watches": sum(criteria.values()),
        "linked": sum(criteria[t] for t in ("longer", "shorter", "same")),
        "campaigns": len(campaigns),
        "changed_campaigns": len(changed_campaigns),
        "end_moves": moves,
        "posthoc_prices_in_different_terms": price_changes,
        "result": criteria,
        "from_watch": complete,
        "last_step": last,
        "whole_days": {
            f"{n}d_{'include' if inc else 'exclude'}": t
            for (n, inc), t in modes.items()
        },
    }


def build(folder):
    for name, checksum in SHA.items():
        with (folder / name).open("rb") as source:
            c.require(hashlib.file_digest(source, "sha256").hexdigest() == checksum)
    summary = {}
    for seller in FILES:
        if UNAVAILABLE[seller][0] != "available":
            continue
        days, audit = zip(*(latest(folder / f"{seller}-{v}.csv") for v in TRIPLET))
        summary[seller] = {"samples": audit, **score(*days)}
        if any(s.blank_rate for s in days):
            summary[seller]["posthoc_normalize_empty_top_rate"] = score(
                *days, normalize=True
            )
    return {
        "source": c.SOURCE,
        "plan_sha256": PLAN_SHA,
        "versions": [*TRIPLET, 689, 695, 696],
        "file_status": UNAVAILABLE,
        "sha256": SHA,
        "sellers": summary,
    }


def validate(report):
    c.require(
        hashlib.sha256(PLAN.read_bytes()).hexdigest()
        == PLAN_SHA
        == report["plan_sha256"]
    )
    c.require(report["source"] == c.SOURCE and report["file_status"] == UNAVAILABLE)
    c.require(
        report["sha256"] == SHA and report["versions"] == [*TRIPLET, 689, 695, 696]
    )
    c.require(
        {
            f"{s}-{v}.csv"
            for s, flags in UNAVAILABLE.items()
            for v, state in zip(report["versions"], flags)
            if state == "available"
        }
        == set(SHA)
    )
    c.require(
        set(report["sellers"])
        == {s for s, flags in UNAVAILABLE.items() if flags[0] == "available"}
    )
    for seller in report["sellers"].values():
        validate_score(seller, seller["samples"])
        if "posthoc_normalize_empty_top_rate" in seller:
            sensitivity = seller["posthoc_normalize_empty_top_rate"]
            c.require(sensitivity["all_watches"] == seller["all_watches"])
            validate_score(sensitivity, seller["samples"])


def validate_score(stats, samples):
    a, b, z = samples
    c.require(a["day"] < b["day"] < z["day"])
    c.require(all(s["branches"] >= stats["common_branches"] > 0 for s in (a, b, z)))
    c.require(all(s["archive_rows"] >= s["latest_day_rows"] for s in (a, b, z)))
    result = Counter(stats["result"])
    c.require(sum(result.values()) == stats["all_watches"])
    c.require(result["longer"] + result["shorter"] + result["same"] == stats["linked"])
    c.require(stats["linked"] >= stats["campaigns"] >= stats["changed_campaigns"] >= 0)
    for stat, source in ((stats["from_watch"], a), (stats["last_step"], b)):
        c.require(
            stat["full_scan_rows"] == source["latest_day_rows"] + z["latest_day_rows"]
        )
        c.require(
            stat["previous_rows"] + stat["added"]
            == stat["latest_rows"] + stat["removed"]
        )
        c.require(
            0
            <= stat.get("checks", 0)
            <= min(
                stats["all_watches"],
                sum(stat[k] for k in ("added", "changed", "removed")),
            )
        )
    c.require(
        stats["from_watch"].get("checks", 0) == stats["all_watches"] - result["same"]
    )
    c.require(sum(stats["end_moves"].values()) == result["longer"] + result["shorter"])
    changed = Counter(stats["posthoc_prices_in_different_terms"])
    for prefix, field_name in (
        ("", "any_shared_price_change"),
        ("missed_", "any_shared_missed"),
    ):
        c.require(
            sum(changed[prefix + label] for label in ("higher", "lower", "mixed"))
            == changed[field_name]
        )
    c.require(
        0
        <= changed["any_shared_missed"]
        <= changed["any_shared_price_change"]
        <= changed["any_shared_rules"]
        <= result["different_terms"]
    )
    c.require(changed["same_item_rules"] <= changed["any_shared_rules"])
    c.require(
        0
        <= changed["missed_changed_price"]
        <= changed["changed_price"]
        <= changed["same_item_rules"]
        <= result["different_terms"]
    )
    for n in c.LEADS:
        for mode in ("include", "exclude"):
            t = stats["whole_days"][f"{n}d_{mode}"]
            c.require(0 <= t["missed_gained"] <= t["gained"] <= result["longer"])
            c.require(0 <= t["missed_lost"] <= t["lost"] <= result["shorter"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    args = parser.parse_args()
    report = build(args.folder) if args.folder else json.loads(OUT.read_bytes())
    validate(report)
    if args.folder:
        OUT.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    for seller, stat in report["sellers"].items():
        print(
            seller,
            stat["all_watches"],
            stat["linked"],
            dict(stat["result"]),
            dict(stat["whole_days"]["7d_exclude"]),
        )


if __name__ == "__main__":
    main()
