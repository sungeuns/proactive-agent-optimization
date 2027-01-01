"""A visible, stable KRW summary for the two-country shipping fixture."""

import argparse
import re
from pathlib import Path

from .woo_watch import Invalid, load
from .zone_offer import COUNTRIES, STYLES, render, sentence, validate


def lines(data):
    validate(data)
    stock = "재고 있음" if data["stock"] else "품절"
    out = [f"상품 {data['sku']} 가격 {data['price']:,}원, {stock}."]
    for country in COUNTRIES:
        rule = data["zones"][country]
        basis = "전" if rule["before_coupon"] else "후"
        out.append(
            f"{country} 배송비 {rule['fee']:,}원, 쿠폰 적용 {basis} {rule['minimum']:,}원 이상 무료."
        )
    return out


def add(html, data):
    if not any(
        html == render(data, style=style, order=order, typed=False)
        for style in STYLES
        for order in (COUNTRIES, COUNTRIES[::-1])
    ):
        raise Invalid("expected a matching plain lab page")
    # Price and stock are already in the heading. Repeat the two shipping rules.
    extra = "".join(f"\n<p>{line}</p>" for line in lines(data)[1:])
    return html.replace("</b>", "</b>" + extra)


def extract(text):
    """Read only the two stable summary sentences. No checkout or alert authority."""
    if type(text) is not str or len(text) > 16384:
        raise Invalid("expected short lab output")
    matches = re.findall(
        r"(?<![A-Za-z0-9])([A-Z]{2}) 배송비 ([0-9,]{1,11})원, 쿠폰 적용 (전|후) ([0-9,]{1,11})원 이상 무료\.",
        text,
    )
    if (
        len(matches) != 2
        or {m[0] for m in matches} != set(COUNTRIES)
        or text.count("원 이상 무료.") != 2
    ):
        raise Invalid("expected two unique complete regional summaries")
    zones = {}
    for country, fee, position, minimum in matches:
        if not all(
            re.fullmatch(r"[1-9][0-9]{0,2}(?:,[0-9]{3}){0,2}", n)
            for n in (fee, minimum)
        ):
            raise Invalid("invalid amount in shipping summary")
        zones[country] = {
            "minimum": int(minimum.replace(",", "")),
            "fee": int(fee.replace(",", "")),
            "before_coupon": position == "전",
        }
    return zones


def checked(text):
    """Compare full readable text against both summaries in our supported templates."""
    zones = extract(text)
    rows = [line for line in text.splitlines() if line]
    if len(rows) != 6:
        raise Invalid("expected the full item, two summaries and both descriptions")
    matched = re.fullmatch(
        r"(?:## )?([A-Za-z0-9][A-Za-z0-9_.-]{0,63}) · KRW ([1-9][0-9]{0,2}(?:,[0-9]{3}){0,2})",
        rows[0],
    )
    if matched is None or rows[1] not in ("재고 있음", "In stock"):
        raise Invalid("missing item or stock")
    item = {
        "sku": matched[1],
        "price": int(matched[2].replace(",", "")),
        "stock": True,
        "zones": zones,
    }
    if rows[2:4] != lines(item)[1:]:
        raise Invalid("summary order or format changed")
    for style in STYLES:
        if style.startswith("ko") != (rows[1] == "재고 있음"):
            continue
        paragraphs = [sentence(c, zones[c], style) for c in COUNTRIES]
        if rows[4:] in (paragraphs, paragraphs[::-1]):
            return item
    raise Invalid("conflicting or unsupported shipping description")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument(
        "--check-text",
        action="store_true",
        help="check a local full extracted article against the two visible summaries",
    )
    args = p.parse_args()
    try:
        if args.check_text:
            with args.input.open("rb") as f:
                raw = f.read(16385)
            if len(raw) > 16384:
                raise Invalid("oversized text")
            values = checked(raw.decode("utf-8-sig"))
        else:
            values = load(args.input)
        print("\n".join(lines(values)))
    except (OSError, ValueError):
        p.exit(
            2,
            "No usable matched lab terms. Check both regions, price and availability.\n",
        )
