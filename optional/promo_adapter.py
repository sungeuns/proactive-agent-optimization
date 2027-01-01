"""Independent checks on synthetic Merchant API inputs and a local-only disclosure example."""

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from tools import perks

from .perk_native import VERSIONS

OUT = Path(__file__).resolve().parents[1] / "results/promo-adapter.json"
HOLD = OUT.with_name("promo-adapter-crossing.json")
VERSION = "3.14.0"
SHA = "45760235aae84dfbc37cd82858c7678f339cf954cb84fc3389f32062888f74de"
AT = "2026-12-26T00:00:00Z"
# One explicit, synthetic merchant/offer/coupon binding. Never infer authority
# from a Google destination or from the availability of a coupon code.
START = "2026-12-01T10:02:03Z"
END = "2030-01-02T10:02:03Z"
ORIGIN = {
    "approved": True,
    "published": True,
    "single_item": True,
    "single_code": True,
    "method": "either",
    "after_discount": True,
    "free": False,
    "price": 110000,
    "shipping": 15000,
    "threshold": 100000,
    "kind": "fixed_cart",
    "amount": "15000",
    "minimum": 100000,
    "maximum": 0,
    "usage_limit": False,
    "per_user": False,
    "quantity_limit": False,
    "created": START,
    "expires": END,
}
CHANGES = {
    "base": {},
    "free": {"free": True},
    "edited": {"amount": "25000"},
    "minimum": {"minimum": 110001},
    "maximum": {"maximum": 109999},
    "no_min": {"minimum": 0},
    **{k: {"single_item": False} for k in ("all", "other", "excluded", "mixed")},
    "fixed_product": {"kind": "fixed_product"},
    "qty_limit": {"kind": "fixed_product", "quantity_limit": True},
    "percent": {"amount": "25", "kind": "percent"},
    "fraction": {"amount": "12.5", "kind": "percent"},
    "nearest": {"amount": "13", "kind": "percent"},
    "global_cap": {"usage_limit": True},
    "spent": {"usage_limit": True},
    "person": {"per_user": True},
    "account": {},
    "sale": {},
    "stackable": {"single_code": False},
    "unset": {"expires": None},
    "derived": {"expires": "2027-06-02T10:02:03Z"},
    "ended": {"expires": "2026-11-01T10:02:03Z"},
    "one_second": {"expires": "2026-12-01T10:02:04Z"},
    "deadline": {"expires": "2030-01-02T10:02:04Z"},
    "withdrawn": {"approved": False},
    "draft": {"published": False},
    "republish": {},
    "us": {},
    "gb": {},
    "sg": {},
}
EXTRA = {
    "base": {},
    "free": {"free": True},
    "fraction_cross": {"amount": "22.5", "kind": "percent"},
    "whole_cross": {"amount": "23", "kind": "percent"},
    "max_cross": {"maximum": 150000},
    "rule_changed": {"method": "min_amount", "free": True},
    "rule_restored": {"free": True},
}


def same(a, b):
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def price(value):
    return {"amountMicros": str(value * 1000000), "currencyCode": "KRW"}


def offers(country):
    return {
        sku: {"offerId": oid, "contentLanguage": "en", "feedLabel": country}
        for sku, oid in (("LAMP", "gla_10"), ("OTHER", "gla_11"))
    }


def mapped(source, name, country, seoul):
    """Independently reconstruct the complete expected synthetic resource."""
    end = source["expires"] or "2027-06-02T10:02:03Z"
    end = max("2026-12-01T10:02:04Z", end)
    tz = timezone(timedelta(hours=9 if seoul else 0))
    until = (
        datetime.fromisoformat(end.replace("Z", "+00:00")).astimezone(tz).isoformat()
    )
    attrs = {
        "offerType": "GENERIC_CODE",
        "genericRedemptionCode": "save10",
        "productApplicability": "ALL_PRODUCTS"
        if name == "all"
        else "SPECIFIC_PRODUCTS",
        "promotionDestinations": ["SHOPPING_ADS"]
        + (["FREE_LISTINGS"] if country in {"KR", "US"} else []),
        "promotionEffectiveTimePeriod": {
            "startTime": "2026-12-01T10:02:03+00:00",
            "endTime": until,
        },
    }
    if source["kind"] == "percent":
        n = str(Decimal(source["amount"]).to_integral_value(rounding=ROUND_HALF_UP))
        attrs.update(couponValueType="PERCENT_OFF", percentOff=n, longTitle=n + "% off")
    else:
        n = int(source["amount"])
        attrs.update(
            couponValueType="MONEY_OFF",
            moneyOffAmount=price(n),
            longTitle=f"{n} KRW off",
        )
    if source["minimum"]:
        attrs["minimumPurchaseAmount"] = price(source["minimum"])
    if source["maximum"]:
        attrs["limitValue"] = price(source["maximum"])
    if name not in ("all", "excluded"):
        attrs["itemIdInclusion"] = ["gla_11" if name == "other" else "gla_10"]
    if name in ("excluded", "mixed"):
        attrs["itemIdExclusion"] = ["gla_10" if name == "excluded" else "gla_11"]
    return {
        "promotionId": "gla_16",
        "contentLanguage": "en",
        "targetCountry": country,
        "redemptionChannel": ["ONLINE"],
        "attributes": attrs,
    }


def project(record):
    """Accept only the approved one-item subset, using paired local settings.

    Work from the same captured store snapshot as the mapper. Cart observations
    are deliberately inaccessible to this function's decision procedure.
    """
    try:
        source = record["source"]
        if record["support"] is not True or record["country_supported"] is not True:
            return None
        mutable = {"kind", "amount", "minimum", "expires", "method", "free"}
        if not same(source, ORIGIN | {k: source[k] for k in mutable}):
            return None
        if (
            source["method"] not in ("either", "min_amount")
            or type(source["free"]) is not bool
            or source["kind"] not in ("fixed_cart", "percent")
            or not re.fullmatch(r"[1-9][0-9]{0,8}", source["amount"])
            or type(source["minimum"]) is not int
            or not 0 <= source["minimum"] <= 999999999
            or not perks.stamp(START)
            <= perks.stamp(AT)
            < perks.stamp(source["expires"])
        ):
            return None
        # This experiment only has two known installation offsets. Require
        # exact agreement on units, identifiers, amount, dates and scope.
        if not same(record["offers"], offers("KR")) or not any(
            same(record["promo"], mapped(source, "base", "KR", seoul))
            for seoul in (False, True)
        ):
            return None
        attrs = record["promo"]["attributes"]
        amount = (
            int(attrs["percentOff"])
            if source["kind"] == "percent"
            else int(attrs["moneyOffAmount"]["amountMicros"]) // 1000000
        )
        coupon = {
            "code": attrs["genericRedemptionCode"],
            "sku": "LAMP",
            "kind": source["kind"],
            "amount": amount,
            "minimum": source["minimum"],
            "free": source["free"] and source["method"] == "either",
        }
        return perks.validate(
            {
                "public_approved": True,
                "sku": "LAMP",
                "price": source["price"],
                "shipping": source["shipping"],
                "threshold": source["threshold"],
                "until": source["expires"],
                "coupons": [coupon],
            }
        )
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def cart(name, source, column):
    count = 2 if column == "pair" else 1
    other = column == "other"
    reject = (
        name
        in {
            "minimum",
            "maximum",
            "spent",
            "account",
            "sale",
            "ended",
            "one_second",
            "draft",
        }
        or name == "max_cross"
        and count == 2
        or name != "all"
        and other != (name in {"other", "excluded"})
    )
    if reject:
        return {
            "status": "coupon_rejected",
            "count": 0,
            "coupon_applied": False,
            "currency": None,
            "decimals": None,
            "discount": None,
            "shipping": None,
            "sku": None,
            "tax": None,
            "total": None,
        }
    gross = source["price"] * count
    discount = (
        int(Decimal(source["amount"]) * gross / 100)
        if source["kind"] == "percent"
        else int(source["amount"]) * (count if name == "fixed_product" else 1)
    )
    delivery = (
        0
        if gross - discount >= source["threshold"]
        or (source["free"] and source["method"] == "either")
        else source["shipping"]
    )
    return {
        "status": "ready",
        "count": count,
        "coupon_applied": True,
        "currency": "KRW",
        "decimals": 0,
        "discount": discount,
        "shipping": delivery,
        "sku": "OTHER" if other else "LAMP",
        "tax": 0,
        "total": gross - discount + delivery,
    }


def expected(seoul):
    rows = {}
    for name, delta in (EXTRA if seoul else CHANGES).items():
        country = name.upper() if name in {"us", "gb", "sg"} else "KR"
        source = ORIGIN | delta
        row = {
            "source": source,
            "support": name not in {"account", "sale"},
            "country_supported": country != "SG",
            "offers": offers(country),
            "promo": mapped(source, name, country, seoul),
        }
        if country == "KR":
            row["cart"] = cart(name, source, "cart")
        if name in {"base", "fixed_product", "qty_limit", "maximum", "max_cross"}:
            row["pair"] = cart(name, source, "pair")
        if name in {"base", "all", "other", "excluded", "mixed"}:
            row["other"] = cart(name, source, "other")
        rows[name] = row
    return {
        "plugin": VERSION,
        "sha256": SHA,
        "versions": VERSIONS | {"timezone": "Asia/Seoul" if seoul else "UTC"},
        "orders": 0,
        "rows": rows,
    }


def audit(data, *, seoul=False):
    if not same(data, expected(seoul)):
        raise ValueError("Unexpected promotion evidence")
    rows = data["rows"]
    published = []
    qualified = []
    for name, row in rows.items():
        doc = project(row)
        if doc is None:
            continue
        for typed in (False, True):
            if not same(perks.parse(perks.render(doc, typed), typed), doc):
                raise ValueError("Failed public round trip")
        private = {
            "synthetic_approved": True,
            "sku": "LAMP",
            "allowed": ["save10"],
            "ceiling": 200000,
            "expires": doc["until"],
        }
        candidates = perks.rank(doc, private, AT)["candidates"]
        quote = row["cart"]
        wanted = (
            []
            if quote["total"] is None
            else [
                {
                    "code": "save10",
                    "discount": quote["discount"],
                    "shipping": quote["shipping"],
                    "estimate": quote["total"],
                }
            ]
        )
        if candidates != wanted:
            raise ValueError("Projection and control disagree")
        if candidates and candidates[0]["estimate"] <= 100000:
            qualified.append(name)
        published.append(name)
    return {
        "promotions": len(rows),
        "carts": sum(k in r for r in rows.values() for k in ("cart", "pair", "other")),
        "same_as_base": sum(r["promo"] == rows["base"]["promo"] for r in rows.values()),
        "accepted": sorted(published),
        "qualified": sorted(qualified),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--preview", choices=sorted(CHANGES.keys() | EXTRA.keys()))
    cli.add_argument("--holdout", action="store_true")
    args = cli.parse_args()
    for holdout, file in ((False, OUT), (True, HOLD)):
        data = json.loads(file.read_bytes())
        summary = audit(data, seoul=holdout)
        if not args.preview:
            print(json.dumps(summary, indent=2))
        elif args.holdout == holdout:
            preview = project(data["rows"].get(args.preview, {}))
            if preview is None:
                cli.error("No approved synthetic disclosure")
            print(perks.render(preview, typed=True))
