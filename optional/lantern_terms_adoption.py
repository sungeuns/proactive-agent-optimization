"""Replay trusted seller snapshots into narrow shipping fragments and compare carts.

The parser accepts only our generated subset. No file uploads, feed discovery,
external schema resolution, shop mutations or live checkout calls.
"""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/lantern-terms-adoption.json"
PLAN = ROOT / "research/lantern-terms-adoption-plan.ko.md"
FOLLOW = PLAN.with_name("lantern-terms-adoption-follow-plan.ko.md")
POSTAL = PLAN.with_name("lantern-terms-adoption-postal-plan.ko.md")
SECOND = "17de5f5237d29ac77b14bd37d68e4cd1d674a4b58582efe6f7fe990650042749"
ZIP_CODES = ("04524", "63122")
FIRST = "64f1ad5d899bbf8d6fb52456b6b8cae2703a45726b49f7a6e949a256446474ab"
PINS = {
    "postage": "b460645a8fb681885119b1d67095a4a4279d062980c64d1bdc988378fee8dc98",
    "patrol": "d86ee15befcbc8a628897d8c60cc9e3774d7b57aa2a0869a6358360b0c38d00d",
}
NS = "http://base.google.com/ns/1.0"
G = "{" + NS + "}"
RULES = ("price_only", "xml_base", "xml_sale", "xml_fixed", "ld_fixed", "force_default")


def check(value):
    if not value:
        raise ValueError("Unexpected shipping evidence")


def won(v):
    check(type(v) in (str, int) and re.fullmatch(r"0|[1-9][0-9]{0,9}", str(v)))
    return int(v)


@dataclass(frozen=True)
class Item:
    sku: str
    base: int
    sale: int
    # (service fee, free shipping minimum) for each configured region
    regions: tuple

    def __post_init__(self):
        check(self.regions and won(self.sale) < won(self.base))
        for fee, minimum in self.regions:
            won(fee)
            won(minimum)

    def amounts(self):
        return tuple(
            0 if self.sale >= minimum else fee for fee, minimum in self.regions
        )


def xml(item, fee, minimum=None):
    """Merchant Center fields from one item during an active, undated sale."""
    root = ET.Element("item", {"xmlns:g": NS})

    def put(parent, name, text):
        ET.SubElement(parent, "g:" + name).text = text

    put(root, "id", item.sku)
    put(root, "price", f"{item.base} KRW")
    put(root, "sale_price", f"{item.sale} KRW")
    shipping = ET.SubElement(root, "g:shipping")
    put(shipping, "country", "KR")
    put(shipping, "price", f"{fee} KRW")
    if minimum is not None:
        rule = ET.SubElement(root, "g:free_shipping_threshold")
        put(rule, "country", "KR")
        put(rule, "price_threshold", f"{minimum} KRW")
    return ET.tostring(root, encoding="utf-8")


def read_xml(raw, sku, use_sale=False):
    # Local generated documents only. Match names by namespace, not by prefix.
    root = ET.fromstring(raw)
    check(root.tag == "item")

    def fields(node, names):
        check(not node.attrib)
        check(sorted(c.tag for c in node) == sorted(G + name for name in names))
        return {c.tag[len(G) :]: c for c in node}

    def token(node):
        check(len(node) == 0 and not node.attrib and node.text)
        return node.text

    def amount(node):
        text = token(node)
        check(text.endswith(" KRW"))
        return won(text[:-4])

    key = "free_shipping_threshold"
    names = ["id", "price", "sale_price", "shipping"]
    if root.find(G + key) is not None:
        names.append(key)
    fields1 = fields(root, names)
    check(token(fields1["id"]) == sku)
    base = amount(fields1["price"])
    price = amount(fields1["sale_price"])
    check(price < base)
    rate = fields(fields1["shipping"], ["country", "price"])
    check(token(rate["country"]) == "KR")
    fee = amount(rate["price"])
    if key in fields1:
        rule = fields(fields1[key], ["country", "price_threshold"])
        check(token(rule["country"]) == "KR")
        if (price if use_sale else base) >= amount(rule["price_threshold"]):
            fee = 0
    return price, fee


def ld(item, fee):
    return json.dumps(
        {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": item.sku,
            "offers": {
                "@type": "Offer",
                "priceCurrency": "KRW",
                "price": item.sale,
                "shippingDetails": {
                    "@type": "OfferShippingDetails",
                    "shippingDestination": {
                        "@type": "DefinedRegion",
                        "addressCountry": "KR",
                    },
                    "shippingRate": {
                        "@type": "MonetaryAmount",
                        "currency": "KRW",
                        "value": fee,
                    },
                },
            },
        },
        separators=(",", ":"),
    ).encode()


def obj(pairs):
    check(len(dict(pairs)) == len(pairs))
    return dict(pairs)


def read_ld(raw, sku, bounds=False):
    def pop(node, kind, name, expected):
        check(isinstance(node, dict) and name in node)
        child = node.pop(name)
        check(node == {"@type": kind, **expected})
        return child

    product = json.loads(raw, object_pairs_hook=obj)
    offer = pop(
        product, "Product", "offers", {"sku": sku, "@context": "https://schema.org"}
    )
    check(isinstance(offer, dict) and "price" in offer)
    price = won(offer.pop("price"))
    detail = pop(offer, "Offer", "shippingDetails", {"priceCurrency": "KRW"})
    rate = pop(
        detail,
        "OfferShippingDetails",
        "shippingRate",
        {"shippingDestination": {"@type": "DefinedRegion", "addressCountry": "KR"}},
    )
    if bounds:
        check(isinstance(rate, dict) and "minValue" in rate)
        low = won(rate.pop("minValue"))
        high = won(pop(rate, "MonetaryAmount", "maxValue", {"currency": "KRW"}))
        check(low <= high)
        return price, low, high
    fee = pop(rate, "MonetaryAmount", "value", {"currency": "KRW"})
    return price, won(fee)


def predict(item):
    if item is None:
        return dict.fromkeys(RULES)
    # The agent sees no customer address. Only publish when the projected
    # offer is identical in every seller region. Forced default is a control.
    rates = item.amounts()
    out = dict.fromkeys(RULES)
    out["price_only"] = (item.sale, 0)
    out["force_default"] = read_xml(xml(item, rates[0]), item.sku)
    if len(set(item.regions)) == 1:
        raw = xml(item, *item.regions[0])
        out["xml_base"] = read_xml(raw, item.sku)
        out["xml_sale"] = read_xml(raw, item.sku, use_sale=True)
    if len(set(rates)) == 1:
        out["xml_fixed"] = read_xml(xml(item, rates[0]), item.sku)
        out["ld_fixed"] = read_ld(ld(item, rates[0]), item.sku)
        check(out["xml_fixed"] == out["ld_fixed"])
    return out


def source(name):
    raw = (ROOT / "results/measured" / f"{name}-store.json").read_bytes()
    check(hashlib.sha256(raw).hexdigest() == PINS[name])
    return json.loads(raw)


def common():
    doc = source("postage")
    base = {sku: price for _, sku, price in doc["baseline"]["api"]}
    for scene in doc["scenes"].values():
        groups = [[] for _ in base]
        for phase, ref in (("now", "carts"), ("after", "restored")):
            settings = scene[phase]["local"]["settings"]
            methods = {
                m["method_id"]: m["settings"]
                for m in settings["methods"]
                if m["enabled"]
            }
            check(settings["locations"] == [{"code": "KR", "type": "country"}])
            check(settings["hide"]["value"] == "yes" and len(methods) == 2)
            flat, free = methods["flat_rate"], methods["free_shipping"]
            check(
                flat["tax_status"]["value"] == "none"
                and flat["type"]["value"] == "class"
            )
            check(free["requires"]["value"] == "min_amount")
            minimum = won(free["min_amount"]["value"])
            for group, p, cart in zip(
                groups, settings["products"], scene[ref], strict=True
            ):
                key = p["shipping_class_id"]
                field = f"class_cost_{key}" if key else "no_class_cost"
                fee = won(flat["cost"]["value"]) + won(flat[field]["value"])
                sku = p["sku"]
                item = Item(sku, base[sku], won(p["price"]), ((fee, minimum),))
                check(cart["item"] == p["id"] and cart["calculated"])
                selected = [r[1] for r in cart["rates"] if r[2]]
                check(selected == [cart["shipping"]])
                group.append((item, (cart["unit"], cart["shipping"], cart["total"])))
        yield from groups


def regional(with_zone=False):
    for store in source("patrol")["stores"]:
        groups = {}
        for sample, carts in zip(store["samples"], store["carts"], strict=True):
            data = sample[2]
            for i, (sku, sale, base, assigned) in enumerate(data["items"]):
                regions = []
                for key in ("default", "63122"):
                    zone = data["zones"][key]
                    regions.append((zone[int(assigned)], zone[2]))
                item = (
                    Item(sku, won(base), won(sale), tuple(regions))
                    if sale is not None
                    else None
                )
                for zone, cart in carts.items():
                    code, price, total, fee = cart[i]
                    check(sku == code)
                    receipt = (won(price), won(fee), won(total)) if price else None
                    check((item is None) == (receipt is None))
                    groups.setdefault((zone, sku), []).append((item, receipt))
        for (zone, _), group in groups.items():
            yield (zone, group) if with_zone else group


def metrics(groups, cap):
    stats = {key: Counter() for key in RULES}
    counts = Counter()
    for group in groups:
        chain = []
        for item, cart in group:
            choices = predict(item)
            counts["observations"] += 1
            if cart is None:
                counts["unavailable"] += 1
                chain.append(None)
                continue
            unit, fee, total = cart
            check(unit == item.sale and total == unit + fee)
            counts["within"] += int(total <= cap)
            if choices["xml_base"] and choices["xml_base"] != choices["xml_sale"]:
                counts["basis_conflicts"] += 1
                if item.sale < item.regions[0][1] < item.base:
                    counts["strictly_between"] += 1
            for key, q in choices.items():
                t = stats[key]
                if q is None:
                    t["hold"] += 1
                    t["hold_within"] += int(total <= cap)
                    continue
                t["exact"] += int(q == (unit, fee))
                t["wrong"] += int(sum(q) != total)
                t["false_in"] += int(sum(q) <= cap < total)
                t["false_out"] += int(total <= cap < sum(q))
            chain.append((cart, choices))
        for a, b in pairwise(chain):
            if not a or not b or a[0][0] != b[0][0]:
                continue
            before, after = a[0][2] <= cap, b[0][2] <= cap
            if before == after:
                continue
            direction = "enter" if after else "exit"
            counts[direction] += 1
            for key in RULES:
                x, y = a[1][key], b[1][key]
                stats[key][direction] += int(
                    x is not None and y is not None and x == a[0][:2] and y == b[0][:2]
                )
    return {
        "cap": cap,
        "counts": dict(counts),
        "methods": {k: dict(t) for k, t in stats.items()},
    }


def initial():
    return {
        "plan": hashlib.sha256(PLAN.read_bytes()).hexdigest(),
        "inputs": PINS,
        "single": metrics(common(), 100000),
        "zones": metrics(regional(), 10000),
    }


MODES = ("every", "possible", "fixed", "range", "fixed_version", "range_version")


def publish(item, version, mode):
    # A range is an order-screening hint only. No country-wide fee when
    # regional amounts differ. The seller-side version reveals no zone ID.
    rates = item.amounts()
    if mode.startswith("range"):
        product = json.loads(ld(item, 0))
        rate = product["offers"]["shippingDetails"]["shippingRate"]
        del rate["value"]
        rate.update(minValue=min(rates), maxValue=max(rates))
        view = read_ld(json.dumps(product), item.sku, bounds=True)
    elif len(set(rates)) == 1:
        price, fee = read_ld(ld(item, rates[0]), item.sku)
        view = price, fee, fee
    else:
        view = item.sale, 0, None  # zero lower bound, unknown total
    return (*view, version if mode.endswith("_version") else None)


def replay(groups, cap):
    records = {
        mode: Counter(
            {
                "carts": 0,
                "correct_entries": 0,
                "missed_entries": 0,
                "false_entries": 0,
                "shipping_entries": 0,
                "shipping_exits": 0,
                "stale_in": 0,
                "stale_out": 0,
            }
        )
        for mode in MODES
    }
    for group in groups:
        signatures = {}
        active = dict.fromkeys(MODES, False)
        previous_key = previous_price = None
        revision = 0
        eligible = False
        for item, cart in group:
            if item is None:
                signatures.clear()
                active = dict.fromkeys(MODES, False)
                previous_key = previous_price = None
                eligible = False
                continue
            # Simulate a seller that advances its own edition on any fee
            # change, including an assignment swap with identical extremes.
            key = item.sku, item.sale, item.amounts()
            revision += int(key != previous_key)
            previous_key = key
            for mode, counts in records.items():
                signal = publish(item, revision, mode)
                possible = signal[0] + signal[1] <= cap
                changed = signal != signatures.get(mode)
                signatures[mode] = signal
                before = active[mode]
                query = mode == "every" or (
                    possible and (mode == "possible" or changed)
                )
                if query:
                    counts["carts"] += 1
                    active[mode] = cart[2] <= cap
                elif not possible:
                    active[mode] = False
                now = active[mode]
                entered = query and now and not before
                actual = cart[2] <= cap
                event = actual and not eligible
                counts["correct_entries"] += int(entered and event)
                counts["missed_entries"] += int(event and not entered)
                counts["false_entries"] += int(entered and not event)
                counts["stale_in"] += int(now and not actual)
                counts["stale_out"] += int(not now and actual)
                if previous_price == item.sale:
                    counts["shipping_entries"] += int(entered and event)
                    counts["shipping_exits"] += int(
                        before and not now and eligible and not actual
                    )
            eligible = cart[2] <= cap
            previous_price = item.sale
    return {mode: dict(c) for mode, c in records.items()}


def swap():
    a = Item("TEST", 11000, 9900, ((300, 20000), (0, 20000)))
    b = Item("TEST", 11000, 9900, tuple(reversed(a.regions)))
    return [[(a, (9900, 300, 10200)), (b, (9900, 0, 9900)), (a, (9900, 300, 10200))]]


def follow():
    first = initial()
    frozen = json.dumps(first, indent=2, sort_keys=True) + "\n"
    check(hashlib.sha256(frozen.encode()).hexdigest() == FIRST)
    return {
        "initial": first,
        "follow": {
            "plan": hashlib.sha256(FOLLOW.read_bytes()).hexdigest(),
            "zones": replay(regional(), 10000),
            "synthetic_swap": replay(swap(), 10000),
        },
    }


def postal_ld(item):
    product = json.loads(ld(item, 0))
    details = []
    for zone, fee in zip(ZIP_CODES, item.amounts(), strict=True):
        detail = json.loads(ld(item, fee))["offers"]["shippingDetails"]
        detail["shippingDestination"]["postalCode"] = zone
        details.append(detail)
    product["offers"]["shippingDetails"] = details
    return json.dumps(product, separators=(",", ":")).encode()


def read_postal(raw, sku, zone):
    product = json.loads(raw, object_pairs_hook=obj)
    check(isinstance(product, dict) and isinstance(product.get("offers"), dict))
    offer = product["offers"]
    details = offer.get("shippingDetails")
    check(isinstance(details, list) and len(details) == len(ZIP_CODES))
    by_zone = {}
    for detail in details:
        check(isinstance(detail, dict))
        dest = detail.get("shippingDestination")
        check(isinstance(dest, dict))
        code = dest.pop("postalCode", None)
        check(code in ZIP_CODES and code not in by_zone)
        offer["shippingDetails"] = detail
        by_zone[code] = read_ld(json.dumps(product), sku)
    check(zone in by_zone)
    return by_zone[zone]


def postal(groups, cap):
    stats = Counter({"mismatch": 0, "missed": 0, "false": 0})
    for zone, group in groups:
        before = eligible = False
        previous = None
        for item, cart in group:
            if not item:
                before = eligible = False
                previous = None
                continue
            raw = postal_ld(item)
            quote = read_postal(raw, item.sku, zone)
            candidate = sum(quote) <= cap
            query = candidate and not before
            confirmed = query and quote == cart[:2]
            actual = cart[2] <= cap
            event = actual and not eligible
            stats["bytes_sum"] += len(raw)
            stats["reads"] += 1
            stats["every_candidate"] += int(candidate)
            stats["only_entry"] += int(query)
            stats["mismatch"] += int(quote != cart[:2])
            stats["missed"] += int(event and not confirmed)
            stats["false"] += int(confirmed and not event)
            stats["correct"] += int(confirmed and event)
            if previous == item.sale:
                stats["shipping_entries"] += int(confirmed and event)
                stats["shipping_exits"] += int(
                    before and not candidate and eligible and not actual
                )
            before = candidate
            eligible = actual
            previous = item.sale
    return dict(stats)


def report():
    result = follow()
    frozen = json.dumps(result, indent=2, sort_keys=True) + "\n"
    check(hashlib.sha256(frozen.encode()).hexdigest() == SECOND)
    result["postal"] = {
        "plan": hashlib.sha256(POSTAL.read_bytes()).hexdigest(),
        "zones": postal(regional(with_zone=True), 10000),
        "swap": postal([(ZIP_CODES[0], swap()[0])], 10000),
    }
    return result


if __name__ == "__main__":
    payload = json.dumps(report(), indent=2, sort_keys=True) + "\n"
    check(payload == OUT.read_text())
    print("Verified", OUT.name)
