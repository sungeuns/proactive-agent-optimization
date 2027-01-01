"""Offline recheck of a fixed set, retaining the incumbent on ties."""

import argparse
import calendar
import csv
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal
from multiprocessing import get_context
from pathlib import Path

from tools.sale_times import require, unique

from . import nativehistory as native
from . import still_history as archive
from .fold import digest

OUT = archive.ROOT / "results/recheck-history.json"
PLAN = archive.ROOT / "research/recheck-history-plan.ko.md"
PIN = "e8fc0597f7b7a8f281382e2d2492dfbb78cdaedffc7c569c9e15fdf535788bbb"
SHIFT = "9a6a0a4f52e79ba3cb35b02df883d611bc1cef68ae2f7d2ce67197ba54bb54d6"
LAGS = (1, 3, 7, 14)
PACKED = {
    "SOS CILI": "340 g",
    "SOS TIRAM": "510 g",
    "SARDIN CAP": "425 g",
    "MINYAK JAGUNG": None,
}
FIELDS = [
    "attempts",
    "incomplete",
    "partial_proof",
    "complete",
    "items",
    "unique",
    "stable",
    "stable_unique",
    "strict_loss",
    "lower5",
    "lower10",
    "hidden_unique",
    "three_plus",
    "stable_three_plus",
    "hidden_three_plus",
    "top_two_wrong",
    "top_two_fallback_wrong",
    "eligible",
    "unavailable",
    "switch",
    "change_in_place",
    "any_change",
    "full_if_changed",
    "changed_items",
    "reprice_winner",
    "challenger_drop",
    "quote_if_any",
    "runner_up_only",
    "inspect_one_then_rest",
    "inspect_two_then_rest",
]


def empty():
    return Counter(dict.fromkeys(FIELDS, 0))


def count(c, old, now):
    """Old sorted by (price, code), now in that exact product order."""
    c["attempts"] += 1
    stable = now[0] == old[0]
    if None in now:
        c["incomplete"] += 1
        c["partial_proof"] += stable and any(x is not None and x < old[0] for x in now)
        return
    n = len(old)
    changed = sum(a != b for a, b in zip(old, now, strict=True))
    best = min(now)
    hidden = stable and best < old[0]
    strict = old[1] > old[0]
    ok = best <= old[0]
    different = ok and best < now[0]
    c["complete"] += 1
    c["items"] += n
    c["inspect_one_then_rest"] += 1 if stable else n
    c["inspect_two_then_rest"] += 2 if stable and old[1] == now[1] else n
    c["unique"] += strict
    c["stable"] += stable
    c["stable_unique"] += stable and strict
    c["three_plus"] += n >= 3
    c["stable_three_plus"] += n >= 3 and stable
    c["eligible"] += ok
    c["unavailable"] += not ok
    c["switch"] += different
    c["change_in_place"] += ok and not different and not stable
    c["any_change"] += changed > 0
    c["full_if_changed"] += n if changed else 0
    c["changed_items"] += changed
    c["quote_if_any"] += ok and changed > 0
    c["reprice_winner"] += ok and (different or not stable)
    c["challenger_drop"] += best < old[0]
    if hidden:
        c["strict_loss"] += 1
        c["lower5"] += best * 100 <= old[0] * 95
        c["lower10"] += best * 100 <= old[0] * 90
        c["hidden_unique"] += strict
        c["hidden_three_plus"] += n >= 3
        c["runner_up_only"] += now[1] < old[0]
        c["top_two_wrong"] += min(now[:2]) > best
        c["top_two_fallback_wrong"] += now[1] == old[1]


def table():
    return {str(k): empty() for k in LAGS}


def compare(histories, last, groups, packed=False):
    totals = table()
    foods = table()
    matched = table()
    for day, day_groups in groups:
        eligible = [
            (str(lag), histories.get(day + lag, {}))
            for lag in LAGS
            if day + lag <= last
        ]
        initial = histories[day]
        for ids, food in day_groups:
            if len(ids) < 2:
                continue
            order = sorted(ids, key=lambda key: (initial[key], key))
            old = tuple(initial[k] for k in order)
            paired = []
            for lag, subsequent in eligible:
                now = tuple(subsequent.get(k) for k in order)
                paired.append((lag, now))
                count(totals[lag], old, now)
                if food:
                    count(foods[lag], old, now)
            # Post hoc common panel to distinguish calendar lag from sampling.
            if (
                packed
                and len(paired) == len(LAGS)
                and all(None not in now for _, now in paired)
            ):
                for lag, now in paired:
                    count(matched[lag], old, now)
    result = {"all": totals}
    if packed:
        result["packed"] = foods
        result["matched"] = matched
    return result


def names():
    path = archive.GROCERY / "lookup_item.csv"
    archive.verify(path, archive.LOOKUP)
    candidates = {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f, strict=True):
            tags = tuple(r[k] for k in ("item_group", "item_category", "unit"))
            words = r["item"].split()
            if not all(tags) or len(words) < 2:
                continue
            prefix = " ".join(words[:2])
            food = (
                tags[0] == "BARANGAN BERBUNGKUS"
                and prefix in PACKED
                and PACKED[prefix] in (None, tags[2])
            )
            code = r["item_code"].encode()
            require(code not in candidates)
            candidates[code] = (tags, prefix, food)
    counts = Counter(candidates.values())
    return {k: v for k, v in candidates.items() if counts[v] > 1}


def prices(month):
    path = archive.GROCERY / f"pricecatcher_{month}.csv"
    archive.verify(path, archive.MONTHS[month])
    tags = names()
    days = defaultdict(dict)
    with path.open("rb") as f:
        require(
            next(f).strip().removeprefix(b"\xef\xbb\xbf")
            == b"date,premise_code,item_code,price"
        )
        for row in f:
            stamp, store, code, raw = row.split(b",")
            if code not in tags:
                continue
            date = int(stamp[8:])
            key = (int(store), code)
            price = Decimal(raw.decode().strip()) * 100
            require(
                price == int(price) > 0
                and key not in days[date]
                and stamp[:7].decode() == month
            )
            days[date][key] = int(price)

    def groups():
        for day, shelf in days.items():
            by_tag = defaultdict(list)
            for key in shelf:
                by_tag[key[0], tags[key[1]]].append(key)
            yield day, ((v, k[1][-1]) for k, v in by_tag.items())

    return compare(
        days, calendar.monthrange(*map(int, month.split("-")))[1], groups(), True
    )


def promotions(seller):
    require(digest(native.h.OUT) == SHIFT)
    raw = native.load(native.h.FOLDER, seller)
    days = {}
    groups = []
    for day, panel in raw.items():
        active = {key: next(iter(p)) for key, p in panel.prices.items() if len(p) == 1}
        by_promotion = defaultdict(set)
        for (product, start), offers in panel.events.items():
            if start <= day and product in active:
                for event, offer, _ in offers:
                    if day < offer.end:
                        by_promotion[product[0], event].add(product)
        days[day.toordinal()] = active
        groups.append(
            (
                day.toordinal(),
                [(v, False) for v in by_promotion.values() if len(v) >= 2],
            )
        )
    return compare(days, max(days), groups)


def sources():
    return {
        "files": {
            p.name: digest(p)
            for p in (PLAN, Path(native.__file__), Path(archive.__file__))
        },
        "lookup": archive.LOOKUP,
        "months": archive.MONTHS,
        "shift": SHIFT,
    }


def gather():
    with ProcessPoolExecutor(max_workers=3, mp_context=get_context("spawn")) as pool:
        seller = {s: pool.submit(promotions, s) for s in native.h.SELLERS}
        monthly = dict(
            zip(archive.MONTHS, pool.map(prices, archive.MONTHS), strict=True)
        )
        ads = {s: task.result() for s, task in seller.items()}
    return {"sources": sources(), "prices": monthly, "promotions": ads}


def combine(data, scope="prices", segment="all"):
    combined = table()
    for values in data[scope].values():
        for lag, c in values[segment].items():
            combined[lag].update(c)
    return combined


def check(data):
    require(data["sources"] == sources())
    require(tuple(data["prices"]) == tuple(archive.MONTHS))
    require(tuple(data["promotions"]) == tuple(native.h.SELLERS))
    for source in ("prices", "promotions"):
        for group in data[source].values():
            require(
                tuple(group)
                == (("all", "packed", "matched") if source == "prices" else ("all",))
            )
            if source == "prices":
                require(len({c["complete"] for c in group["matched"].values()}) == 1)
                for lag, c in group["all"].items():
                    for key in ("packed", "matched"):
                        require(all(v <= c[k] for k, v in group[key][lag].items()))
            for section in group.values():
                require(tuple(section) == tuple(map(str, LAGS)))
                for c in section.values():
                    require(tuple(c) == tuple(FIELDS))
                    require(all(type(v) is int and v >= 0 for v in c.values()))
                    require(c["complete"] + c["incomplete"] == c["attempts"])
                    require(c["partial_proof"] <= c["incomplete"])
                    require(c["eligible"] + c["unavailable"] == c["complete"])
                    require(
                        c["lower10"]
                        <= c["lower5"]
                        <= c["strict_loss"]
                        <= c["stable"]
                        <= c["eligible"]
                    )
                    require(
                        c["hidden_unique"]
                        <= c["stable_unique"]
                        <= c["unique"]
                        <= c["complete"]
                    )
                    require(
                        c["top_two_fallback_wrong"]
                        <= c["top_two_wrong"]
                        <= c["hidden_three_plus"]
                        <= c["strict_loss"]
                    )
                    require(
                        c["hidden_three_plus"]
                        <= c["stable_three_plus"]
                        <= c["three_plus"]
                        <= c["complete"]
                    )
                    require(
                        c["strict_loss"]
                        <= c["switch"]
                        <= c["reprice_winner"]
                        <= c["quote_if_any"]
                        <= c["any_change"]
                    )
                    require(
                        c["any_change"]
                        <= c["changed_items"]
                        <= c["full_if_changed"]
                        <= c["items"]
                    )
                    require(c["switch"] + c["change_in_place"] == c["reprice_winner"])
                    require(
                        c["runner_up_only"] + c["top_two_fallback_wrong"]
                        <= c["strict_loss"]
                    )
                    require(c["challenger_drop"] <= c["reprice_winner"])
                    require(c["complete"] <= c["inspect_one_then_rest"] <= c["items"])
                    require(
                        2 * c["complete"] <= c["inspect_two_then_rest"] <= c["items"]
                    )


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = load()
    if args.replay:
        require(gather() == data)
    print(
        "source scope lag complete unchanged strict_loss full_if_changed reprice_winner"
    )
    for source, group in (
        ("prices", "all"),
        ("prices", "packed"),
        ("prices", "matched"),
        ("promotions", "all"),
    ):
        for lag, c in combine(data, source, group).items():
            print(
                source,
                group,
                lag,
                *[
                    c[k]
                    for k in (
                        "complete",
                        "stable",
                        "strict_loss",
                        "full_if_changed",
                        "reprice_winner",
                    )
                ],
            )


if __name__ == "__main__":
    main()
