"""Reconstruct which changes a per-item revision can detect. Read-only lab histories."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from typing import NamedTuple

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/still-scope-plan.ko.md"
OUT = ROOT / "results/still-scope.json"
PINS = {
    "patrol-store": "d86ee15befcbc8a628897d8c60cc9e3774d7b57aa2a0869a6358360b0c38d00d",
    "stamp-store": "8b15b867473f65498ce8a50bc60e7b3c6ba78438676362f0eaef0ae9f81425cf",
    "rung-store": "1a9c6b32fd0091cfdbb6f54c08a9e8e3d946fd86e750f0969c07e208498c4f23",
    "bounds-store": "f6820351011ba24c143ee5dfa8ebcd521c62ad031f6e9fe4f17c3c722dbcf95c",
    "zone-sparse": "30fe7da9ea8120429b1daebc82658d31ad04be02219394df3d890110086e79ea",
}
PRIMARY = ("patrol-store", "stamp-store", "rung-store")
CODES = ("04524", "63122")
SKUS = tuple(f"X{n}" for n in range(34, 42))
METHODS = (
    "discard",
    "store",
    "product",
    "class",
    "wrongZone",
    "band",
    "rules",
    "exact",
)
GAPS = ("exact", "sellerMissMiddle", "sellerMissLast", "gapRefuse")
FIELDS = (
    "kept",
    "wrong",
    "keptEligible",
    "falsePass",
    "miss",
    "wrongWithin",
    "aba",
    "discardedStable",
)


def source(name):
    raw = (ROOT / "results/measured" / (name + ".json")).read_bytes()
    require(sha256(raw).hexdigest() == PINS[name])
    return json.loads(raw, object_pairs_hook=unique)


class Observation(NamedTuple):
    start: int
    end: int
    cart: tuple[int, int] | None  # Exact unit and delivery, or Store API refusal.
    signals: dict


def seller(item, tariffs, code):
    _, price, regular, member = item
    require(type(member) is bool and code in CODES)
    amount = int(price) if price is not None else None
    require((amount is None and regular is None) or (amount and regular == "11000"))
    zones = {"04524": tariffs["default"], "63122": tariffs["63122"]}

    def terms(pc):
        if amount is None:
            return None
        normal, special, threshold = zones[pc]
        fee = 0 if amount >= threshold else special if member else normal
        return amount, fee

    exact = terms(code)
    return {
        "product": amount,
        "class": (amount, member),
        "wrongZone": terms("63122" if code == "04524" else "04524"),
        "band": (amount, (sum(exact) + 499) // 500 if exact else None),
        "rules": (amount, member, *zones[code]),
        "exact": exact,
    }


def tracks(shop):
    require(shop["orders"] == 0)
    data = {(pc, sku): [] for pc in CODES for sku in SKUS}
    refusals = []
    rows = zip(
        shop["samples"], shop["timing"], shop["carts"], shop["steps"], strict=True
    )
    for n, ((a, b, raw), timing, carts, _) in enumerate(rows):
        require(timing["applied"] <= a < b <= timing["sampled"])
        require(tuple(r[0] for r in raw["items"]) == SKUS)
        signals = {
            (pc, item[0]): seller(item, raw["zones"], pc)
            for pc in CODES
            for item in raw["items"]
        }
        store = tuple(s["exact"] for s in signals.values())
        for pc in CODES:
            start, end = timing[pc]
            require(timing["sampled"] <= start < end)
            for sku, (key, unit, total, fee) in zip(SKUS, carts[pc], strict=True):
                require(key == sku)
                if unit is None:
                    require(total is None and fee is None)
                    cart = None
                    refusals.append(
                        [n, pc, sku, 400, "woocommerce_rest_product_out_of_stock"]
                    )
                else:
                    cart = (int(unit), int(fee))
                    require(sum(cart) == int(total))
                view = signals[pc, sku]
                require(cart == view["exact"])
                data[pc, sku].append(
                    Observation(start, end, cart, view | {"store": store, "discard": n})
                )
    require(sorted(refusals) == sorted(shop["rejected"]))
    return data


def last_change(samples):
    # Equal endpoints alone cannot prove continuity when the seller saw an edit.
    return max(
        (i for i, (a, b) in enumerate(pairwise(samples), 1) if a != b), default=0
    )


def retain(window, method):
    if method == "gapRefuse":
        return False
    if method in ("sellerMissMiddle", "sellerMissLast"):
        require(len(window) == 3)
        window = (window[0], window[2 if method == "sellerMissMiddle" else 1])
        method = "exact"
    return last_change(x.signals[method] for x in window) == 0


def compare(series, span=1, ttl=3000):
    methods = METHODS if span == 1 else GAPS
    tested = {m: dict.fromkeys(FIELDS, 0) for m in methods}
    counts = Counter(
        dict.fromkeys(
            (
                "pairs",
                "noQuote",
                "expired",
                "tested",
                "oldEligible",
                "stable",
                "aba",
                "stockOut",
                "feeOnly",
                "unitChanged",
            ),
            0,
        )
    )
    for track in series:
        for i in range(len(track) - span):
            w = track[i : i + span + 1]
            require(all(a.end < b.start for a, b in pairwise(w)))
            old, new = w[0].cart, w[-1].cart
            counts["pairs"] += 1
            if old is None:
                counts["noQuote"] += 1
                continue
            if ttl is not None and w[-1].end - w[0].start >= ttl:
                counts["expired"] += 1
                continue
            counts["tested"] += 1
            old_ok = sum(old) <= 10000
            new_ok = new is not None and sum(new) <= 10000
            same = all(x.cart == old for x in w)
            aba = old == new and not same
            counts["oldEligible"] += old_ok
            counts["stable"] += same
            counts["aba"] += aba
            if old != new:
                counts[
                    "stockOut"
                    if new is None
                    else "feeOnly"
                    if old[0] == new[0]
                    else "unitChanged"
                ] += 1
            for method, score in tested.items():
                if not retain(w, method):
                    score["discardedStable"] += same
                    continue
                score["kept"] += 1
                score["keptEligible"] += old_ok
                score["aba"] += aba
                score["wrong"] += old != new
                score["falsePass"] += old_ok and not new_ok
                score["miss"] += not old_ok and new_ok
                score["wrongWithin"] += old_ok and new_ok and old != new
    require(tested["exact"]["kept"] == counts["stable"])
    return {"counts": dict(counts), "methods": tested}


def controls(stores):
    out = {}
    for a, b in (("initial", "repeat"), ("repeat", "outside"), ("move", "repeatMove")):
        checked = []
        for shop in stores:
            i, j = sorted(shop["steps"].index(s) for s in (a, b))
            require(i + 1 == j)
            checked.extend(track[i : j + 1] for track in tracks(shop).values())
        result = compare(checked, ttl=None)
        require(result["counts"]["stable"] == result["methods"]["exact"]["kept"] == 32)
        out[a + "-" + b] = result["counts"]["stable"]
    return out


def details(series):
    """Post hoc split of changed shipping rules and the masked cart states."""
    fees, restored, stale = Counter(), Counter(), Counter()
    for track in series:
        for a, b in pairwise(track):
            if (
                b.end - a.start >= 3000
                or not a.cart
                or not b.cart
                or a.cart == b.cart
                or a.cart[0] != b.cart[0]
            ):
                continue
            _, active, *rates, threshold = a.signals["rules"]
            _, current, *costs, cutoff = b.signals["rules"]
            changed = [
                name
                for name, changed in (
                    ("class", active != current),
                    ("rates", rates != costs),
                    ("threshold", threshold != cutoff),
                )
                if changed
            ]
            require(changed)
            fees["+".join(changed)] += 1
        for a, b, c in zip(track, track[1:], track[2:], strict=False):
            if not a.cart or c.end - a.start >= 5000 or b.cart == c.cart:
                continue
            if a.cart == c.cart:
                restored[
                    "stock"
                    if b.cart is None
                    else "unit"
                    if a.cart[0] != b.cart[0]
                    else "fee"
                ] += 1
            if a.cart == b.cart:
                stale[
                    "stock"
                    if c.cart is None
                    else "unit"
                    if a.cart[0] != c.cart[0]
                    else "fee"
                ] += 1
    return {
        "feeOnly3s": dict(fees),
        "aba5s": dict(restored),
        "missedLast5s": dict(stale),
    }


def public_pairs(rows, unit_limit, total_limit):
    stats = Counter(
        dict.fromkeys(
            ("pairs", "outOfStock", "same", "changed", "falsePass", "miss"), 0
        )
    )
    for left, right in pairwise(rows):
        require(left.keys() == right.keys())
        for sku, (signal, cart) in left.items():
            next_signal, current = right[sku]
            stats["pairs"] += 1
            if cart is None or current is None:
                stats["outOfStock"] += 1
                continue
            if signal == next_signal:
                stats["same"] += 1
                stats["changed"] += cart != current
                old_ok = cart[0] <= unit_limit and sum(cart) <= total_limit
                new_ok = current[0] <= unit_limit and sum(current) <= total_limit
                stats["falsePass"] += old_ok and not new_ok
                stats["miss"] += new_ok and not old_ok
    return stats


def public():
    bounds = source("bounds-store")
    sparse = source("zone-sparse")
    require(bounds["orders"] == sparse["orders"] == 0)
    summary = Counter()
    for scene in bounds["scenes"].values():
        rows = []
        for frame in scene:
            row = {}
            for product in frame["products"]:
                sku = product["sku"]
                cart = frame["carts"][sku]
                signal = product, frame["html"][sku]
                unit = int(product["prices"]["price"])
                if cart["status"] == "ready":
                    require(
                        product["is_in_stock"]
                        and cart["total"] == unit + cart["shipping"]
                    )
                    row[sku] = (signal, (unit, cart["shipping"]))
                else:
                    require(
                        not product["is_in_stock"] and cart["status"] == "unavailable"
                    )
                    row[sku] = (signal, None)
            rows.append(row)
        summary.update(public_pairs(rows, 97000, 100000))
    rows = []
    for case in sparse["cases"]:
        row = {}
        for signal, (sku, p, total, fee) in zip(
            case["public"], case["quotes"], strict=True
        ):
            require(signal == [sku, p] and int(total) == int(p) + int(fee))
            row[sku] = (signal, (int(p), int(fee)))
        rows.append(row)
    return {
        "productsAndHtml": dict(summary),
        "skuAndUnit": dict(public_pairs(rows, 9800, 10000)),
    }


def build():
    stores = {name: source(name)["stores"] for name in PRIMARY}
    groups = {
        name: [track for shop in shops for track in tracks(shop).values()]
        for name, shops in stores.items()
    }
    series = [track for tracks_ in groups.values() for track in tracks_]
    return {
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "inputs": PINS,
        "carts": sum(map(len, series)),
        "bySource3s": {name: compare(group) for name, group in groups.items()},
        "adjacent": {
            str(ttl) if ttl else "all": compare(series, ttl=ttl)
            for ttl in (1000, 2000, 3000, 5000, None)
        },
        "gap5s": compare(series, span=2, ttl=5000),
        "postHoc": details(series),
        "controls": controls(stores["patrol-store"]),
        "public": public(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    result = build()
    if parser.parse_args().write:
        with OUT.open("x") as f:
            json.dump(result, f, indent=2)
            f.write("\n")
    require(result == json.loads(OUT.read_bytes(), object_pairs_hook=unique))
    print(result["carts"], "cart observations verified against five offline histories")


if __name__ == "__main__":
    main()
