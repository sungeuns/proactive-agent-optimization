"""Compare promotional copy and a separate numeric field on pinned retailer notices.

Only frequency tables are retained. A difference is a reconciliation signal.
Neither column establishes the amount a shopper would pay.
"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from html import escape
from typing import NamedTuple
from xml.etree import ElementTree

from tools.sale_times import require, unique

from . import nativehistory as n

h = n.h
OUT = h.OUT.with_name("fold-source.json")
PLAN = h.PLAN.with_name("fold-source-plan.ko.md")
PLAN_SHA = "769e61aa988ecbed5ac6b8ece92fe91ec1819ef6a233ff2ce168d02b526b551f"
MANIFEST = "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6"
RESULT_SHA = "f921a61490fd57601e7b92f0a74360d705d0e9ce0865630c5eabd810cc856c16"
SPLITS = {"exploration": 762, "comparison": 756, "holdout": 749}
CREDIT = {
    "source": "Open Israeli Supermarkets, erlichsefi, Israeli Supermarkets 2024, PromoFull",
    "url": "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024",
    "changes": "Noncommercial research. Aggregated comparisons of descriptions and item amounts.",
    "license": "https://creativecommons.org/licenses/by-nc-sa/3.0/igo/",
}
NUMBER = re.compile(r"[0-9]+(?:[.][0-9]+)?")
ENDING = re.compile(r"ב\s*-?\s*[0-9]+(?:[.][0-9]{1,2})?\s*\Z")
GAPS = (1, 5, 10, 20, 50)  # Exploratory, after inspecting comparison data.


class Capture(n.Capture):
    """Keep descriptions before Snapshot consumes a restored row."""

    def clear(self):
        super().clear()
        self.words = {}
        self.descriptions = set()
        self.codes = set()

    def add(self, row):
        super().add(row)
        key = row["chainid"], row["storeid"], row["promotionid"]
        self.words.setdefault(key, row["promotiondescription"])
        # Exclude even inactive and unpriced notices from later novelty claims.
        self.descriptions.add(row["promotiondescription"])
        raw = row.get("groups", row.get("promotionitems", ""))
        self.codes.update(re.findall(r'"itemcode"\s*:\s*"([0-9]+)"', raw))


class Row(NamedTuple):
    branch: tuple
    sku: str
    text: str
    amount: Decimal


class Bin(NamedTuple):
    digits: int  # number of numeric tokens, capped at two
    anywhere: bool
    last: str
    marked: bool


def compare(text, amount):
    numbers = [Decimal(s) for s in NUMBER.findall(text)]
    if not numbers:
        return Bin(0, False, "absent", False)
    last = numbers[-1]
    if last == 0:
        kind = "zero"
    elif last < amount:
        kind = "lower"
    else:
        kind = "higher" if last > amount else "same"
    return Bin(min(2, len(numbers)), amount in numbers, kind, bool(ENDING.search(text)))


def paired(text, amount):
    """Pass only copy to the text reader. Test explicit field parity separately."""
    encoded = escape(text).replace("\r", "&#13;")
    page = ElementTree.fromstring(f"<p>{encoded}</p>")
    copy = page.text or ""
    require(copy == text)
    value = format(amount, "f")
    table = ElementTree.fromstring(
        f"<table><tr><th>discountedprice</th><td>{value}</td></tr></table>"
    )
    wire = json.dumps({"discountedprice": value})
    require(
        table[0][0].text == "discountedprice"
        and Decimal(table[0][1].text)
        == Decimal(json.loads(wire)["discountedprice"])
        == amount
    )
    return compare(copy, amount)


def score(freq):
    """Compute every extraction result from a joint histogram. No prices needed."""
    stats = {
        "links": sum(freq.values()),
        "no_equal_number": 0,
        "tokens_0_1_many": [0, 0, 0],
        "last_zero": 0,
        "readers": {
            key: {"same": 0, "lower": 0, "higher": 0, "abstain": 0}
            for key in ("last", "single", "marked_end")
        },
    }
    for (digits, anywhere, last, marked), count in freq.items():
        require(type(count) is int and count > 0)
        require(type(digits) is int and 0 <= digits <= 2)
        require(type(anywhere) is bool and type(marked) is bool)
        require(last in ("absent", "zero", "lower", "same", "higher"))
        require((digits == 0) == (last == "absent"))
        require(not marked or digits > 0)
        require(last != "same" or anywhere)
        require(not anywhere or digits == 2 or last == "same")
        stats["no_equal_number"] += count * (not anywhere)
        stats["tokens_0_1_many"][digits] += count
        stats["last_zero"] += count * (last == "zero")
        for reader, allowed in (
            ("last", True),
            ("single", digits == 1),
            ("marked_end", marked),
        ):
            picked = last if allowed and last not in ("absent", "zero") else "abstain"
            stats["readers"][reader][picked] += count
    return stats


def summarize(outcomes):
    groups = Counter(outcomes)
    return {
        "bins": [[*key, count] for key, count in sorted(groups.items())],
        "counts": score(groups),
    }


def mismatch(groups):
    """One vote per SKU. 'any' and 'all' bound selection of one link per SKU."""
    return {
        "keys": len(groups),
        "any_missing": sum(any(v) for v in groups.values()),
        "all_missing": sum(all(v) for v in groups.values()),
    }


def breakdown(rows, seen_text, seen_code):
    counted = Counter()
    product_copy = {}
    distinct = {}
    novel = Counter()
    unseen_both = Counter()
    by_sku = defaultdict(list)
    by_branch = defaultdict(list)
    tails = {direction: [0] * len(GAPS) for direction in ("lower", "higher")}
    for row in rows:
        result = paired(row.text, row.amount)
        if result.last in tails:
            last = Decimal(NUMBER.findall(row.text)[-1])
            for i, gap in enumerate(GAPS):
                if abs(last - row.amount) * 100 > row.amount * gap:
                    tails[result.last][i] += 1
        counted[result] += 1
        product_copy[row.sku, row.text, row.amount] = result
        distinct[row.text, row.amount] = result
        by_sku[row.sku].append(not result.anywhere)
        by_branch[row.branch, row.sku].append(row.amount)
        if row.text not in seen_text:
            novel[result] += 1
            if row.sku not in seen_code:
                unseen_both[result] += 1
    return {
        "paired_html_json_checked": len(rows),
        "connections": summarize(counted),
        "sku_copy_amount": summarize(product_copy.values()),
        "copy_amount": summarize(distinct.values()),
        "new_copy": summarize(novel),
        "new_copy_and_sku": summarize(unseen_both),
        "sku": mismatch(by_sku),
        "exploratory_strict_gap_percent": {"thresholds": list(GAPS), **tails},
        "branch_sku": {
            "keys": len(by_branch),
            "multiple_events": sum(len(v) > 1 for v in by_branch.values()),
            "different_amounts": sum(len(set(v)) > 1 for v in by_branch.values()),
        },
    }


def extract(day, offers, units):
    rows = []
    active = 0
    eligible = 0
    for key, offer in offers.items():
        if not offer.start <= day < offer.end:
            continue
        active += 1
        eligible += bool(units[key])
        for code, amount in units[key].items():
            require(code in units.codes)
            rows.append(Row(key[:2], code, units.words[key], amount))
    return rows, {"valid": len(offers), "active": active, "eligible": eligible}


def manifest():
    raw = h.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == MANIFEST)
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    return h.verify(json.loads(raw, object_pairs_hook=unique))["sellers"]


def run():
    sources = manifest()
    data = {}
    for seller, source in sources.items():
        data[seller] = {}
        seen_text, seen_code = set(), set()
        for split, version in SPLITS.items():
            name = f"{seller}-{version}.csv"
            units = Capture()
            day, offers, audit = h.read(h.FOLDER / name, units)
            require(audit["sha256"] == source["files"][name]["sha256"])
            rows, counts = extract(day, offers, units)
            data[seller][split] = {
                "version": version,
                "day": str(day),
                "events": counts,
                **breakdown(rows, seen_text, seen_code),
            }
            seen_text.update(units.descriptions)
            seen_code.update(units.codes)
    return {"credit": CREDIT, "plan": PLAN_SHA, "manifest": MANIFEST, "sellers": data}


def check(data):
    sources = manifest()
    require(data["plan"] == PLAN_SHA and data["manifest"] == MANIFEST)
    require(data["credit"] == CREDIT and data["sellers"].keys() == sources.keys())
    for seller, results in data["sellers"].items():
        require(results.keys() == SPLITS.keys())
        for split, version in SPLITS.items():
            row = results[split]
            src = sources[seller]["files"][f"{seller}-{version}.csv"]
            require(row["version"] == version and row["day"] == src["day"])
            events = row["events"]
            require(
                0
                <= events["eligible"]
                <= events["active"]
                <= events["valid"]
                == src["valid"]
            )
            nrows = row["paired_html_json_checked"]
            require(events["eligible"] <= nrows)
            bins = {}
            for level in (
                "connections",
                "sku_copy_amount",
                "copy_amount",
                "new_copy",
                "new_copy_and_sku",
            ):
                freq = Counter({Bin(*b): count for *b, count in row[level]["bins"]})
                require(summarize(freq) == row[level])
                bins[level] = freq
            base = bins["connections"]
            require(bins["copy_amount"] <= bins["sku_copy_amount"] <= base)
            require(bins["new_copy_and_sku"] <= bins["new_copy"] <= base)
            if split == "exploration":
                require(bins["new_copy_and_sku"] == base)
            require(sum(base.values()) == nrows)
            sku, local = row["sku"], row["branch_sku"]
            require(0 <= sku["keys"] <= sum(bins["sku_copy_amount"].values()))
            require(sku["keys"] <= local["keys"] <= nrows)
            require(
                0
                <= local["different_amounts"]
                <= local["multiple_events"]
                <= min(local["keys"], nrows - local["keys"])
            )
            missing = row["connections"]["counts"]["no_equal_number"]
            gaps = row["exploratory_strict_gap_percent"]
            require(gaps["thresholds"] == list(GAPS))
            for direction in ("lower", "higher"):
                nums = gaps[direction]
                require(
                    len(nums) == len(GAPS)
                    and all(type(i) is int and i >= 0 for i in nums)
                )
                require(nums == sorted(nums, reverse=True))
                require(
                    nums[0]
                    <= row["connections"]["counts"]["readers"]["last"][direction]
                )
            require(
                0
                <= sku["all_missing"]
                <= sku["any_missing"]
                <= min(sku["keys"], missing)
            )
            require(sku["keys"] - sku["all_missing"] <= nrows - missing)
    return data


def verify():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == RESULT_SHA)
    return check(json.loads(raw, object_pairs_hook=unique))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--crosscheck",
        action="store_true",
        help="recompute with all six pinned local files",
    )
    options = parser.parse_args()
    data = verify()
    if options.crosscheck:
        require(run() == data)
    print(
        "Verified six promotion-copy comparisons"
        + (" against inputs." if options.crosscheck else ".")
    )


if __name__ == "__main__":
    main()
