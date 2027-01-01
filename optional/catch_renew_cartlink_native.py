"""Offline verification of real Store API totals, saved lines, and preflight side effects."""

import json
from hashlib import sha256

from . import catch_renew_cartlink_native_basket as basket
from . import catch_renew_cartlink_native_live as lab

OUT = lab.ROOT / "results/catch-renew-cartlink-native.json"
RAW = OUT.parent / "measured" / OUT.name
SECOND = RAW.with_name("catch-renew-cartlink-native-basket.json")
PIN = "bdbcc5dd40ed753dca885b28fcda80cd3ec6b1fe72b802a68919546ea544897f"
PAIR = "009f6b25e4419f1483494ca605963322c34a8d6c04d24bbd94eb6626c036c9d3"
need = lab.need
NAMES = [
    "active",
    "repeat",
    "pricePlusOne",
    "priceLower",
    "canceled",
    "shippingPlusOne",
    "shippingBack",
    "lastUnit",
    "out",
    "outAgain",
    "restored",
    "backorder",
    "restocked",
    "draft",
    "draftAgain",
    "republished",
    "free",
    "paid",
    "virtual",
    "coupon",
    "expiredCoupon",
    "couponGone",
    "before",
    "start",
    "inside",
    "atEnd",
    "after",
    "taxed",
]
ARMS = [
    "active",
    "pricePlusOne",
    "shippingPlusOne",
    "canceled",
    "out",
    "backorder",
    "draft",
    "lateDraft",
    "expiredCoupon",
]
ABSENT = {"draft", "draftAgain", "republished", "lateDraft"}
ERRORS = {
    "draft": "cart_item_error",
    "out": "product_out_of_stock",
    "expiredCoupon": "cart_coupon_error",
}


def same(a, b):
    need(
        json.dumps(a, sort_keys=True, allow_nan=False)
        == json.dumps(b, sort_keys=True, allow_nan=False)
    )


def load(path, pin, inputs):
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == pin)
    doc = json.loads(raw)
    same(doc["inputs"], inputs)
    same(doc["packages"], lab.runtime.PACKAGES)
    version = doc["versions"]
    need(
        version["wordpress"] == "7.2"
        and version["woocommerce"] == "11.4.1"
        and version["timezone"] == "Asia/Seoul"
    )
    need(
        not any(
            x in raw.lower()
            for x in (
                b"token",
                b"nonce",
                b"http:",
                b"https:",
                b"postcode",
                b"/tmp/",
                b"email",
                b"@",
            )
        )
    )
    return doc


def currency(d):
    need(
        d["currency_code"] == "KRW"
        and type(d["currency_minor_unit"]) is int
        and d["currency_minor_unit"] == 0
    )


def read(response):
    """Verify all line and shipping contributions independently of the final total."""
    need(
        response["status"] == 200
        and response["bytes"] > 0
        and response["sent"] <= response["done"]
    )
    c = response["cart"]
    t = c["totals"]
    currency(t)
    lines = c["items"]
    need(len(lines) == c["items_count"] and not c["fees"])
    keys = []
    subtotal = net = tax = 0
    for row in lines:
        p = row["prices"]
        v = row["totals"]
        currency(p)
        currency(v)
        need(row["quantity"] == 1 and row["key"] not in keys and not row["variation"])
        need(
            p["price"] == v["line_subtotal"]
            and int(p["raw_prices"]["price"])
            == int(p["price"]) * 10 ** p["raw_prices"]["precision"]
        )
        subtotal += int(v["line_subtotal"])
        net += int(v["line_total"])
        tax += int(v["line_total_tax"])
        keys.append(row["key"])
    shipping = 0
    if c["needs_shipping"]:
        need(c["has_calculated_shipping"] and len(c["shipping_rates"]) == 1)
        pack = c["shipping_rates"][0]
        same(pack["destination"], {"country": "KR"})
        same(c["shipping_address"], {"country": "KR"})
        same(
            sorted([(r["key"], r["quantity"]) for r in pack["items"]]),
            sorted([(key, 1) for key in keys]),
        )
        for method in pack["shipping_rates"]:
            currency(method)
        selected = [r for r in pack["shipping_rates"] if r["selected"] is True]
        need(
            len(selected) == 1
            and selected[0]["taxes"] == "0"
            and selected[0]["price"] == t["total_shipping"]
            and t["total_shipping_tax"] == "0"
        )
        shipping = int(t["total_shipping"])
    else:
        need(
            not c["has_calculated_shipping"]
            and not c["shipping_rates"]
            and t["total_shipping"] is None
            and t["total_shipping_tax"] is None
        )
    need(
        t["total_discount"] == str(subtotal - net) and t["total_items"] == str(subtotal)
    )
    need(
        t["total_fees"] == "0"
        and t["total_tax"] == str(tax)
        and t["total_price"] == str(net + tax + shipping)
    )
    return int(t["total_price"])


def single(name, response, source, after, pid):
    total = read(response)
    c = response["cart"]
    detail = source["before"]
    terms = source["terms"]
    at = detail["time"]
    need(at <= response["sent"] // 1000)
    onsale = terms["sale"] is not None and terms["start"] <= at <= terms["end"]
    unit = terms["sale"] if onsale else 120000
    need(detail["unit"] == unit and detail["onSale"] is onsale)
    need(
        detail["published"] is (terms["status"] == "publish")
        and detail["quantity"] == terms["stock"]
    )
    need(
        detail["backorder"] is (name == "backorder")
        and detail["stock"] is (name not in ("out", "outAgain"))
    )
    err = "draft" if name in ABSENT else "out" if name == "outAgain" else name
    same(
        [e["code"] for e in c["errors"]],
        ["woocommerce_rest_" + ERRORS[err]] if err in ERRORS else [],
    )
    if name in ABSENT:
        need(c["items"] == [] and total == 0)
        same(after, [0, 0, 0, None])
        return total
    need(len(c["items"]) == 1)
    item = c["items"][0]
    need(
        item["sku"] == "CL-01"
        and item["id"] == pid
        and item["prices"]["price"] == str(unit)
    )
    need(
        item["backorders_allowed"] is terms["backorders"]
        and not item["show_backorder_badge"]
    )
    need(item["quantity_limits"]["maximum"] == (terms["stock"] or 9999))
    need(c["needs_shipping"] is (name != "virtual"))
    need(len(c["coupons"]) == int(name == "coupon"))
    if name in ("free", "paid"):
        methods = c["shipping_rates"][0]["shipping_rates"]
        same(
            [(r["method_id"], r["selected"]) for r in methods],
            [("flat_rate", name == "paid"), ("free_shipping", name == "free")],
        )
    expected = (
        unit
        + (0 if name in ("free", "virtual") else terms["shipping"])
        + {"taxed": 9500, "coupon": -3000}.get(name, 0)
    )
    need(total == expected)
    same(after, [1, 1, int(name == "coupon"), total])
    return total


def series(doc):
    rows = doc["cases"]
    same(list(rows), NAMES)
    need(doc["sku"] == "CL-01" and len(doc["sessions"]) == 26)
    for i, setup in enumerate(doc["sessions"], 1):
        calls = [["", 200], ["/update-customer", 200], ["/add-item", 201]]
        if i in (3, 4):
            calls.append(["/select-shipping-rate", 200])
        if i in (6, 16, 25):
            calls.append(["/apply-coupon", 200])
        same(setup, calls)
    previous = {}
    totals = {}
    changed = []
    for name, r in rows.items():
        session = r["session"]
        if session in previous:
            same(r["before"]["session"], previous[session])
        totals[name] = single(name, r, r, r["after"], doc["product"])
        previous[session] = r["after"]
        if r["before"]["session"] != r["after"]:
            changed.append(name)
    same(sorted(previous), [1, 2, 3, 4, 5, 6, 7, 26])
    t = rows["start"]["terms"]["start"]
    for name, delta in zip(
        ["before", "start", "inside", "atEnd", "after"], [-1, 0, 2, 4, 5], strict=True
    ):
        row = rows[name]
        need(
            row["sent"] // 1000
            == row["done"] // 1000
            == row["before"]["time"]
            == t + delta
            and row["terms"]["end"] == t + 4
        )
    return {"total": totals, "savedChanges": changed}


def compare(doc):
    result = {}
    for offset, policy in enumerate(("direct", "public")):
        arm = doc["comparison"][policy]
        same(list(arm), ARMS)
        pubbytes = cartbytes = 0
        reads = []
        changes = []
        removals = []
        for pos, (name, row) in enumerate(arm.items(), 8 + offset * len(ARMS)):
            need(row["session"] == pos)
            same(
                row["initial"],
                [1, 1, 1, 97000] if name == "expiredCoupon" else [1, 1, 0, 100000],
            )
            same(row["initial"], row["mid"])
            same(row["mid"], row["before"]["session"])
            public = row["public"]
            allow = policy == "direct"
            if policy == "public":
                need(public["done"] >= public["sent"] and public["bytes"] > 0)
                pubbytes += public["bytes"]
                if name == "draft":
                    need(
                        public["status"] == 404
                        and public["code"] == "woocommerce_rest_product_invalid_id"
                    )
                else:
                    product = public["product"]
                    need(
                        public["status"] == 200
                        and product["id"] == doc["product"]
                        and product["sku"] == "CL-01"
                    )
                    currency(product)
                    allow = (
                        product["is_purchasable"]
                        and product["is_in_stock"]
                        and not product["is_on_backorder"]
                        and product["on_sale"]
                        and product["price"] == "95000"
                    )
                need(
                    allow
                    == (
                        name
                        in {"active", "shippingPlusOne", "lateDraft", "expiredCoupon"}
                    )
                )
            else:
                need(public is None)
            res = row["response"]
            if allow:
                if public:
                    need(public["done"] <= res["sent"])
                single(name, res, row, row["after"], doc["product"])
                reads.append(name)
                cartbytes += res["bytes"]
            else:
                need(res is None)
                same(row["after"], row["mid"])
            if row["initial"] != row["after"]:
                changes.append(name)
            if row["initial"][:3] != row["after"][:3]:
                removals.append(name)
        result[policy] = {
            "publicGET": 9 * offset,
            "cartGET": len(reads),
            "publicBytes": pubbytes,
            "cartBytes": cartbytes,
            "reads": reads,
            "savedChanges": changes,
            "removedProductOrCoupon": removals,
        }
    return result


def multi(doc):
    cases = doc["cases"]
    names = ["regular", "sale", "otherChanged", "otherGone", "otherRestored"]
    same(list(cases), names)
    same(
        doc["calls"],
        [["", 200], ["/update-customer", 200], ["/add-item", 201], ["/add-item", 201]]
        + [["", 200]] * 5,
    )
    totals = {}
    before = [2, 2, 0, 135000]
    for i, (name, row) in enumerate(cases.items()):
        same(before, row["before"]["session"])
        totals[name] = read(row)
        c = row["cart"]
        units = [[120000, 10000], [95000, 10000], [95000, 10001], [95000], [95000]][i]
        same(
            [(x["id"], x["sku"], int(x["prices"]["price"])) for x in c["items"]],
            [(doc["ids"][k], f"CL-0{k + 1}", v) for k, v in enumerate(units)],
        )
        same(
            [x["code"] for x in c["errors"]],
            [] if i < 3 else ["woocommerce_rest_cart_item_error"],
        )
        need(totals[name] == sum(units) + 5000)
        before = [len(units), len(units), 0, totals[name]]
        same(row["after"], before)
    return totals


def summarize():
    doc = load(RAW, PIN, lab.pins())
    extra = load(SECOND, PAIR, basket.pins())
    return {
        "sources": [PIN, PAIR],
        "versions": doc["versions"],
        "sessions": len(doc["sessions"]) + 1,
        "single": series(doc),
        "comparison": compare(doc),
        "multi": multi(extra),
    }


def check():
    expected = summarize()
    same(expected, json.loads(OUT.read_bytes()))
    return expected


if __name__ == "__main__":
    print(json.dumps(check()["comparison"]))
