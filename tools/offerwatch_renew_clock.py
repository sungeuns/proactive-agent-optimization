"""Compare a WooCommerce sale-price fragment and a single Offer. No network."""

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

LIMIT = 65536
CURRENCY = (
    '<span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">₩</span>'
)
DATE_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))"
)
NUMBER = r"(?:[1-9][0-9]{0,2}(?:,[0-9]{3}){1,2}|[1-9][0-9]{0,8})"
PAIR = re.compile(
    rf"Original price was: (₩?)({NUMBER})(₩?)\.</span>.*?"
    rf"Current price is: (₩?)({NUMBER})(₩?)\.</span>"
)


def require(ok):
    if not ok:
        raise ValueError("지원하는 WooCommerce 할인 형식과 일치하지 않습니다.")


def clock(value):
    require(
        isinstance(value, str)
        and DATE_TIME.fullmatch(value)
        and not value.endswith("-00:00")
    )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        interval = parsed - datetime(1970, 1, 1, tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("마감 날짜나 시각을 확인하세요.") from None
    require(interval.days >= 0)
    return (interval.days * 86400 + interval.seconds) * 1000


def part(tag, label, number, left):
    printed = CURRENCY + number if left else number + CURRENCY
    spoken = "₩" + number if left else number + "₩"
    return (
        f'<{tag} aria-hidden="true"><span class="woocommerce-Price-amount amount">'
        f"<bdi>{printed}</bdi></span></{tag}>"
        + (" " if tag == "del" else "")
        + f'<span class="screen-reader-text">{label}: {spoken}.</span>'
    )


def price_html(raw):
    # Only the measured English get_price_html fragment, including accessibility
    # duplicates, is supported. Reject other templates instead of guessing.
    body, mark, suffix = raw.replace("&#8361;", "₩").partition(" <time ")
    match = PAIR.search(body)
    require(match)
    left, old, right, before, new, after = match.groups()
    require((left, right) == (before, after) and left + right == "₩")
    expected = part("del", "Original price was", old, left)
    expected += part("ins", "Current price is", new, left)
    require(body == expected)
    unit = int(new.replace(",", ""))
    require(unit < int(old.replace(",", "")))
    if not mark:
        return unit, None
    stamp = re.fullmatch(r'datetime="([^"]+)">\1</time>', suffix)
    require(stamp)
    return unit, clock(stamp[1])


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj))
    return obj


def unit_price(obj):
    require(isinstance(obj, dict) and obj.get("priceCurrency") == "KRW")
    value = obj.get("price")
    require(type(value) in (int, str) and re.fullmatch(r"[1-9][0-9]{0,8}", str(value)))
    return int(value)


def offer_json(raw):
    try:
        obj = json.loads(
            raw, object_pairs_hook=unique, parse_constant=lambda _: require(False)
        )
    except (ValueError, RecursionError):
        raise ValueError("단일 Offer JSON을 확인하세요.") from None
    unit = unit_price(obj)
    require(
        obj.get("@type") == "Offer"
        and obj.get("availability") == "https://schema.org/InStock"
    )
    require(
        obj.keys()
        <= {
            "@type",
            "priceSpecification",
            "priceValidUntil",
            "availability",
            "url",
            "seller",
            "price",
            "priceCurrency",
            "validFrom",
            "validThrough",
            "checkoutPageURLTemplate",
            "shippingDetails",
        }
    )
    specs = obj.get("priceSpecification")
    require(isinstance(specs, list) and len(specs) == 2)
    current, regular = specs
    require(unit_price(current) == unit < unit_price(regular))
    for spec in specs:
        require(spec.get("@type") == "UnitPriceSpecification")
        require(
            spec.keys()
            <= {"@type", "price", "priceCurrency", "validThrough", "priceType"}
        )
    require(
        "priceType" not in current
        and regular.get("priceType") == "https://schema.org/ListPrice"
    )
    start = clock(obj["validFrom"]) if "validFrom" in obj else None
    end = clock(obj["validThrough"]) if "validThrough" in obj else None
    require(start is None or end is None or start < end)
    # Native simple-product dates are shop-local, and never exact deadlines.
    dates = [value["validThrough"] for value in specs if "validThrough" in value]
    if "priceValidUntil" in obj:
        dates.append(obj["priceValidUntil"])
    for day in dates:
        require(
            isinstance(day, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day)
        )
        clock(day + "T00:00:00Z")
    active_dates = {obj["priceValidUntil"]} if "priceValidUntil" in obj else set()
    if "validThrough" in current:
        active_dates.add(current["validThrough"])
    if end is not None:
        active_dates.add(obj["validThrough"][:10])
    require(len(active_dates) <= 1)
    return unit, end


def parse_price(raw: str, fmt: str) -> tuple[int, int | None]:
    """Read current KRW and optional exact sale end in Unix milliseconds."""
    require(isinstance(raw, str) and 0 < len(raw) <= LIMIT and fmt in ("html", "json"))
    require(len(raw.encode("utf-8")) <= LIMIT)
    raw = raw.strip(" \r\n\t")
    return price_html(raw) if fmt == "html" else offer_json(raw)


def compare(html, offer):
    hp, he = parse_price(html, "html")
    jp, je = parse_price(offer, "json")
    if hp != jp:
        return "가격이 다릅니다. 같은 상품의 같은 시점과 통화를 확인하세요."
    if he is None and je is None:
        return "가격 일치. 양쪽 모두 정확한 마감이 없습니다. 시간대가 있는 종료 시각을 추가하세요."
    if he is None:
        return "가격 일치. Offer에만 정확한 마감이 있습니다. HTML에도 같은 시각을 time 태그로 표시하세요."
    if je is None:
        return "가격 일치. HTML에만 정확한 마감이 있습니다. Offer 바로 아래 validThrough를 확인하세요."
    if he != je:
        return "가격 일치. 마감이 다릅니다. 시간대와 캐시 갱신 시점을 확인하세요."
    return "가격과 마감 일치. 상품 식별자, 재고, 배송비 포함 합계와 실제 유효 기간은 따로 확인하세요."


def read(path):
    require(path.is_file())
    with path.open("rb") as source:
        data = source.read(LIMIT + 1)
    require(len(data) <= LIMIT)
    return data.decode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--html", type=Path, required=True, help="get_price_html() fragment"
    )
    parser.add_argument(
        "--json", type=Path, required=True, help="single WooCommerce Offer"
    )
    args = parser.parse_args()
    try:
        result = compare(read(args.html), read(args.json))
    except (ValueError, OSError):
        parser.error(
            "각 64 KiB 이하 UTF-8 파일을 사용하세요. 영문 기본 원화 할인 조각과 단일 재고 보유 Offer 및 날짜 형식을 확인하세요."
        )
    print(result)


if __name__ == "__main__":
    main()
