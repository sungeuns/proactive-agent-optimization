"""Recheck deadlines and apparent withdrawals in the archived Shift panel."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from functools import lru_cache
from typing import NamedTuple

from . import shift_history as h
from .shift_history import require

OUT = h.OUT.with_name("switch-history.json")
PLAN = h.PLAN.with_name("switch-history-plan.ko.md")
ARCHIVE = "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6"
PLAN_SHA = "d6a76d2ca03f67fdc8f2c6c808ce5e450c0e97f51312214ad72b89411d73f597"
PIN = "e5b9c06d8d4165faefee5f7555f086f568018e2876d92ec8e4bc4c3f5b4001fa"
FIELDS = (
    "clubid",
    "clubs",
    "additionaliscoupon",
    "additionalrestrictions",
    "redemptionlimit",
    "minnoofitemoffered",
    "minnoofitemofered",
    "minqty",
    "maxqty",
    "minpurchaseamount",
)
PRICE = (
    "groups",
    "promotionitems",
    "discountedprice",
    "discountedpricepermida",
    "discountrate",
    "discounttype",
    "rewardtype",
)
IGNORED = ("promotionupdatetime", "promotionupdatedate")
METHODS = ("keep", "twoDays", "byVisit", "refresh")
CREDIT = {
    "source": "erlichsefi and Open Israeli Supermarkets, Israeli Supermarkets 2024, versions 749-762",
    "url": "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024/versions/762",
    "license": "https://creativecommons.org/licenses/by-nc-sa/3.0/igo/",
    "changes": "Non-commercial aggregate adaptation under CC BY-NC-SA 3.0 IGO. Restored repeated values and compared consecutive branch notices to later observations.",
}


class Detail(NamedTuple):
    price: bytes
    eligibility: tuple
    rest: bytes
    priced: bool


@lru_cache(maxsize=512)
def priced(raw):
    return bool(h.a.h.prices(raw))


class Capture(dict):
    def add(self, row):
        key = row["chainid"], row["storeid"], row["promotionid"]
        if key in self:
            return
        body = row.get("groups", row.get("promotionitems", ""))
        amounts = [row.get(f) for f in PRICE]
        rest = {k: v for k, v in row.items() if k not in FIELDS + IGNORED}
        self[key] = Detail(
            bytes.fromhex(h.b.digest(json.dumps(amounts).encode())),
            tuple(row.get(f) for f in FIELDS),
            bytes.fromhex(h.b.digest(json.dumps(rest, sort_keys=True).encode())),
            priced(body),
        )


def load(files):
    series = {}
    for filename in sorted(files):
        data = Capture()
        day, offers, audit = h.read(h.FOLDER / filename, data)
        require(files[filename]["sha256"] == audit["sha256"])
        require(audit["valid"] == files[filename]["valid"])
        series[day] = (offers, data)
    return series


def edits(series):
    counts = Counter(
        active=0,
        observed=0,
        fixed=0,
        changed=0,
        only=0,
        priced=0,
        pricedChanged=0,
        pricedOnly=0,
        strict=0,
        later=0,
        earlier=0,
    )
    fields = Counter(dict.fromkeys(FIELDS, 0))
    for (d, (left, x)), (_, (right, y)) in h.pairwise(series.items()):
        for k, a in left.items():
            if not a.start <= d < a.end:
                continue
            counts["active"] += 1
            b = right.get(k)
            if not b:
                continue
            counts["observed"] += 1
            if a.start != b.start or x[k].price != y[k].price:
                continue
            counts["fixed"] += 1
            counts["priced"] += x[k].priced
            if a.terms == b.terms:
                counts["strict"] += 1
                counts["later"] += a.end < b.end
                counts["earlier"] += a.end > b.end
            if x[k].eligibility != y[k].eligibility:
                counts["changed"] += 1
                counts["pricedChanged"] += x[k].priced
                only = x[k].rest == y[k].rest
                counts["only"] += only
                counts["pricedOnly"] += x[k].priced and only
                for f, l, r in zip(
                    FIELDS, x[k].eligibility, y[k].eligibility, strict=True
                ):
                    fields[f] += l != r
    return {"totals": counts, "fields": fields}


def summary():
    return {
        method: Counter(lookups=0, hits=0, false=0, missed=0, gain=0, loss=0)
        for method in METHODS
    }


def trial(rows, a, b, c, visit, checks, inclusive=False):
    def live(v):
        return visit <= v.end if inclusive else visit < v.end

    truth = live(c)
    old = live(a)
    for name, check in zip(METHODS, checks, strict=True):
        choice = live(b) if check else old
        score = rows[name]
        score["lookups"] += check
        score["hits"] += choice and truth
        score["false"] += choice and not truth
        score["missed"] += not choice and truth
        score["gain"] += truth and choice and not old
        score["loss"] += truth and not choice and old


def measure(series, ahead):
    counts = Counter(
        active=0,
        missingB=0,
        branchGap=0,
        sameReturn=0,
        branchReturn=0,
        changedB=0,
        stableB=0,
        missingC=0,
        changedC=0,
        judged=0,
        later=0,
        earlier=0,
        reverted=0,
        priced=0,
    )
    requested = Counter(dict.fromkeys(METHODS, 0))
    results = {k: summary() for k in ("exclusive", "inclusive", "priced")}
    for (d, (left, x)), (today, (middle, _)) in h.pairwise(series.items()):
        visit = today + timedelta(days=ahead)
        if visit not in series:
            continue
        right, _ = series[visit]
        branches = {k[:2] for k in middle}
        for k, a in left.items():
            if not a.start <= d < a.end:
                continue
            counts["active"] += 1
            checks = (False, (a.end - today).days <= 2, a.end <= visit, True)
            for name, check in zip(METHODS, checks, strict=True):
                requested[name] += check
            b, c = middle.get(k), right.get(k)
            if b is None:
                gap = k[:2] not in branches
                back = c == a and visit < a.end
                counts["missingB"] += 1
                counts["branchGap"] += gap
                counts["sameReturn"] += back
                counts["branchReturn"] += gap and back
                continue
            if (b.start, b.terms) != (a.start, a.terms):
                counts["changedB"] += 1
                continue
            counts["stableB"] += 1
            if c is None:
                counts["missingC"] += 1
                continue
            if (c.start, c.terms) != (a.start, a.terms):
                counts["changedC"] += 1
                continue
            counts["judged"] += 1
            counts["later"] += a.end < b.end
            counts["earlier"] += a.end > b.end
            counts["reverted"] += a.end != b.end and c.end == a.end
            args = a, b, c, visit, checks
            trial(results["exclusive"], *args)
            trial(results["inclusive"], *args, inclusive=True)
            if x[k].priced:
                counts["priced"] += 1
                trial(results["priced"], *args)
    return {"counts": counts, "requested": requested, **results}


def calculate():
    known = json.loads(h.OUT.read_bytes())
    require(h.b.digest(h.OUT.read_bytes()) == ARCHIVE)
    data = {}
    for name in h.SELLERS:
        series = load(known["sellers"][name]["files"])
        require(
            len(series) == 13
            and all((b - a).days == 1 for a, b in h.pairwise(list(series)[1:]))
        )
        data[name] = {
            "edits": edits(series),
            "visits": {str(n): measure(series, n) for n in (1, 3, 7)},
        }
    return {"credit": CREDIT, "archive": ARCHIVE, "plan": PLAN_SHA, "sellers": data}


def verify(doc):
    require(
        doc["credit"] == CREDIT
        and doc["archive"] == ARCHIVE == h.b.digest(h.OUT.read_bytes())
    )
    require(doc["plan"] == PLAN_SHA == h.b.digest(PLAN.read_bytes()))
    require(doc["sellers"].keys() == h.SELLERS.keys())
    for seller in doc["sellers"].values():
        e = seller["edits"]["totals"]
        require(
            e["pricedOnly"]
            <= e["only"]
            <= e["changed"]
            <= e["fixed"]
            <= e["observed"]
            <= e["active"]
        )
        require(e["earlier"] + e["later"] <= e["strict"] <= e["fixed"])
        require(e["pricedOnly"] <= e["pricedChanged"] <= e["priced"] <= e["fixed"])
        for visit in seller["visits"].values():
            c = visit["counts"]
            require(c["active"] == c["missingB"] + c["changedB"] + c["stableB"])
            require(c["stableB"] == c["missingC"] + c["changedC"] + c["judged"])
            require(c["branchReturn"] <= c["sameReturn"] <= c["missingB"])
            require(c["branchReturn"] <= c["branchGap"] <= c["missingB"])
            require(c["reverted"] <= c["later"] + c["earlier"] <= c["judged"])
            for mode in ("exclusive", "inclusive", "priced"):
                n = c["priced" if mode == "priced" else "judged"]
                baseline = visit[mode]["keep"]
                for name, row in visit[mode].items():
                    require(row["lookups"] <= visit["requested"][name] <= c["active"])
                    require(row["hits"] + row["missed"] + row["false"] <= n)
                    require(
                        row["hits"] + row["missed"]
                        == baseline["hits"] + baseline["missed"]
                    )
                    require(row["hits"] - baseline["hits"] == row["gain"] - row["loss"])
    return doc


def verified():
    require(h.b.digest(OUT.read_bytes()) == PIN)
    return verify(json.loads(OUT.read_bytes()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    data = verified()
    if parser.parse_args().crosscheck:
        require(data == calculate())
    print("Verified revision and missing-notice counts for two retailers.")


if __name__ == "__main__":
    main()
