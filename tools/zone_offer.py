"""Render paired synthetic shipping pages in KRW. No publication or checkout."""

import argparse
import json
import re
from pathlib import Path

from .woo_list import SKU
from .woo_watch import Invalid, load, unique, unsupported

COUNTRIES = ("KR", "JP")
STYLES = ("ko", "en", "ko_alt", "en_alt")
START = '<script type="application/json" id="offerwatch-shipping">'
END = "</script>"


def validate(data):
    if (
        type(data) is not dict
        or set(data) != {"sku", "price", "stock", "zones"}
        or type(data["sku"]) is not str
        or not SKU.fullmatch(data["sku"])
        or type(data["stock"]) is not bool
        or type(data["price"]) is not int
        or not 0 < data["price"] < 10**9
        or type(data["zones"]) is not dict
        or set(data["zones"]) != set(COUNTRIES)
    ):
        raise Invalid("expected one KRW lab offer with KR and JP terms")
    for terms in data["zones"].values():
        if (
            type(terms) is not dict
            or set(terms) != {"minimum", "fee", "before_coupon"}
            or type(terms["before_coupon"]) is not bool
            or any(
                type(terms[k]) is not int or not 0 < terms[k] < 10**9
                for k in ("minimum", "fee")
            )
        ):
            raise Invalid("unsupported public shipping terms")
    return data


def sentence(country, rule, style):
    before = rule["before_coupon"]
    fee = f"{rule['fee']:,}"
    floor = f"{rule['minimum']:,}"
    ko = "전" if before else "후"
    en = "before" if before else "after"
    return {
        "ko": f"{country} 배송비 {fee}원. 쿠폰 적용 {ko} 주문액이 {floor}원 이상이면 무료입니다.",
        "ko_alt": f"{country}에서는 쿠폰 할인 {ko} 금액이 {floor}원에 못 미치면 배송료 {fee}원을 내고, 그 외에는 무료입니다.",
        "en": f"{country} shipping costs KRW {fee}. Free for orders of KRW {floor} or more {en} the coupon.",
        "en_alt": f"{country} orders below KRW {floor} {en} applying a coupon incur KRW {fee} shipping. Otherwise shipping is free.",
    }[style]


def render(data, *, style="ko", order=COUNTRIES, typed=True):
    validate(data)
    if (
        style not in STYLES
        or tuple(order) not in (COUNTRIES, COUNTRIES[::-1])
        or type(typed) is not bool
    ):
        raise Invalid("unsupported template")
    lang = style[:2]
    title = "배송 조건" if lang == "ko" else "Shipping terms"
    parts = [
        f'<!doctype html><html lang="{lang}"><head><meta charset="utf-8"><title>{title}</title></head><body>',
        f"<h1>{data['sku']} · KRW {data['price']:,}</h1>",
        "<b>"
        + (
            ("재고 있음" if data["stock"] else "품절")
            if lang == "ko"
            else ("In stock" if data["stock"] else "Sold out")
        )
        + "</b>",
        *(f"<p>{sentence(key, data['zones'][key], style)}</p>" for key in order),
    ]
    if typed:
        parts.append(
            START + json.dumps(data, separators=(",", ":"), sort_keys=True) + END
        )
    return "\n".join([*parts, "</body></html>"])


def block(html):
    """Read the typed arm alone. The caller must validate the matching visible copy."""
    if (
        type(html) is not str
        or len(html) > 8192
        or len(re.findall(r"<script", html, re.IGNORECASE)) != 1
        or html.count(START) != 1
        or html.count(END) != 1
    ):
        raise Invalid("expected exactly one lab shipping block")
    raw, closed, _ = html.split(START)[1].partition(END)
    if not closed:
        raise Invalid("unclosed shipping block")
    try:
        return validate(
            json.loads(raw, object_pairs_hook=unique, parse_constant=unsupported)
        )
    except (ValueError, RecursionError, OverflowError):
        raise Invalid("invalid lab shipping block") from None


def read(html, country="KR"):
    if country not in COUNTRIES:
        raise Invalid("unsupported country")
    return block(html)["zones"][country]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("--style", choices=STYLES, default="ko")
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--plain", action="store_true")
    args = p.parse_args()
    print(
        render(
            load(args.input),
            style=args.style,
            order=COUNTRIES[::-1] if args.reverse else COUNTRIES,
            typed=not args.plain,
        )
    )
