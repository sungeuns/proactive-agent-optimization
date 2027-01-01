"""Offline rehearsal for one approved KRW item from a local Woo promotion snapshot."""

import argparse
import json
import re
from pathlib import Path

from . import perks
from .sale_times import iso, parse_time


def check(ok):
    if not ok:
        raise ValueError("Review disclosure, shipping and supported coupon conditions.")


def fields(data, required, optional=""):
    keys = set(required.split())
    check(type(data) is dict and keys <= data.keys() <= keys.union(optional.split()))


def identifier(value):
    check(type(value) is str and re.fullmatch("gla_[1-9][0-9]{0,17}", value))
    return value


def krw(data):
    fields(data, "amountMicros currencyCode")
    value = data["amountMicros"]
    check(data["currencyCode"] == "KRW" and type(value) is str)
    check(re.fullmatch("[1-9][0-9]{0,8}000000", value))
    return int(value) // 1000000


def end(period, now):
    fields(period, "startTime endTime")
    start, stop = (parse_time(period[k]) for k in ("startTime", "endTime"))
    check(start <= now < stop)
    return stop


def project(entry, permit, now):
    fields(entry, "promotion free unrestricted", "native_percent")
    p = entry["promotion"]
    fields(p, "promotionId contentLanguage targetCountry redemptionChannel attributes")
    pid = identifier(p["promotionId"])
    check(p["contentLanguage"] == permit["language"] and p["targetCountry"] == "KR")
    check(p["redemptionChannel"] == ["ONLINE"] and entry["unrestricted"] is True)
    a = p["attributes"]
    fields(
        a,
        "offerType genericRedemptionCode productApplicability itemIdInclusion "
        "couponValueType promotionEffectiveTimePeriod",
        "promotionDisplayTimePeriod minimumPurchaseAmount moneyOffAmount percentOff "
        "longTitle promotionDestinations",
    )
    check(a["productApplicability"] == "SPECIFIC_PRODUCTS")
    check(a["itemIdInclusion"] == [permit["item"]])
    check(a["offerType"] == "GENERIC_CODE")
    code = perks.code(a["genericRedemptionCode"])
    check(permit["approved"].get(pid) == code)
    stop = end(a["promotionEffectiveTimePeriod"], now)
    if "promotionDisplayTimePeriod" in a:
        stop = min(stop, end(a["promotionDisplayTimePeriod"], now))
    if a["couponValueType"] == "MONEY_OFF":
        check("native_percent" not in entry)
        check("percentOff" not in a and "moneyOffAmount" in a)
        kind, amount = "fixed_cart", krw(a["moneyOffAmount"])
    else:
        check(a["couponValueType"] == "PERCENT_OFF" and "moneyOffAmount" not in a)
        pct = a.get("percentOff")
        check(type(pct) is str and re.fullmatch("[1-9][0-9]?", pct))
        kind, amount = "percent", int(pct)
        check(
            type(entry.get("native_percent")) is int
            and entry["native_percent"] == amount
        )
    minimum = krw(a["minimumPurchaseAmount"]) if "minimumPurchaseAmount" in a else 0
    return (
        pid,
        stop,
        {
            "code": code,
            "sku": permit["sku"],
            "kind": kind,
            "amount": amount,
            "minimum": minimum,
            "free": entry["free"],
        },
    )


def convert(permit, snapshot, at):
    perks.stamp(at)
    now = parse_time(at)
    fields(permit, "public_approved sku item language window approved")
    check(permit["public_approved"] is True and permit["language"] in ("en", "ko"))
    identifier(permit["item"])
    stop = end(permit["window"], now)
    approved = permit["approved"]
    check(type(approved) is dict and 1 <= len(approved) <= 64)
    fields(snapshot, "sku item price shipping threshold rule rows")
    check(permit["sku"] == snapshot["sku"] and permit["item"] == snapshot["item"])
    check(snapshot["rule"] == "after_discount_or_coupon")
    entries = snapshot["rows"]
    check(type(entries) is list and len(entries) == len(approved))
    coupons = {}
    for entry in entries:
        pid, until, coupon = project(entry, permit, now)
        check(pid not in coupons)
        coupons[pid] = coupon
        stop = min(stop, until)
    return perks.validate(
        {
            "public_approved": True,
            "sku": permit["sku"],
            "until": iso(stop),
            **{k: snapshot[k] for k in ("price", "shipping", "threshold")},
            "coupons": [coupons[k] for k in sorted(coupons, key=lambda k: int(k[4:]))],
        }
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("permit", type=Path)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--at", required=True)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                convert(perks.read(args.permit), perks.read(args.snapshot), args.at)
            )
        )
    except (OSError, ValueError, RecursionError):
        parser.error(
            "Check approved codes, item, dates, delivery and supported discounts."
        )


if __name__ == "__main__":
    main()
