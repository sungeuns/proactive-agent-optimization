"""Offline comparison for one known Product. Never reads a network address."""

import argparse
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.lantern_forecast import ISO, block, need, valid_sku

SAMPLE = Path(__file__).resolve().parents[1] / "examples/lantern/forecast-product.json"


def integer(value):
    need(type(value) in (str, int) and re.fullmatch("[1-9][0-9]{0,11}", str(value)))
    return int(value)


def when(raw):
    need(
        type(raw) is str
        and re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))",
            raw,
        )
        and not raw.endswith("-00:00")
    )
    t = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    need(2000 <= t.year <= 2100)
    return t.astimezone(timezone.utc)


def clean(items):
    o = dict(items)
    need(len(o) == len(items))
    return o


def reject(_):
    raise ValueError("Invalid number")


def woo_dates(offer, clock):
    """Recognize the narrow Woo price array. Never derive an alarm from a date."""
    if "priceSpecification" not in offer and "priceValidUntil" not in offer:
        return False
    day = offer.get("priceValidUntil")
    specs = offer.get("priceSpecification")
    need(type(day) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day))
    need(type(specs) is list and len(specs) in (1, 2))
    for i, spec in enumerate(specs):
        need(type(spec) is dict and spec.get("@type") == "UnitPriceSpecification")
        need(
            not set(spec).difference(
                (
                    "@type",
                    "price",
                    "priceCurrency",
                    "validThrough",
                    "valueAddedTaxIncluded",
                    "priceType",
                )
            )
        )
        need(
            spec.get("priceCurrency") == "KRW"
            and type(spec.get("valueAddedTaxIncluded")) is bool
        )
        amount = integer(spec.get("price"))
        if i:
            need(
                spec.get("priceType") == "https://schema.org/ListPrice"
                and amount > integer(offer["price"])
            )
        else:
            need(
                "priceType" not in spec
                and spec.get("validThrough") == day
                and amount == integer(offer.get("price"))
            )
    # A bare calendar date on the same day is ambiguous without a full interval.
    if "validThrough" in offer:
        need(
            day == offer["validThrough"][:10]
            if type(offer["validThrough"]) is str
            else False
        )
    else:
        need(date.fromisoformat(day) > clock.date())
    return True


def audit(source, *, sku, current, now, approved_time=None):
    """Compare the first visible parser candidate with a merchant-supplied live price.

    Assumes validFrom inclusive, validThrough exclusive, and integer KRW.
    Availability must be explicit on every price. No URL or other fields exported.
    """
    valid_sku(sku)
    limit = integer(current)
    clock = when(now)
    need(type(source) is bytes and 0 < len(source) <= 131072)
    item = json.loads(
        source.decode("utf-8-sig"), object_pairs_hook=clean, parse_constant=reject
    )
    need(
        type(item) is dict
        and item.get("@context") in ("https://schema.org", "https://schema.org/")
        and item.get("@type") == "Product"
        and item.get("sku") == sku
        and "@graph" not in item
    )
    offers = item.get("offers")
    if type(offers) is dict:
        offers = [offers]
    need(type(offers) is list and 1 <= len(offers) <= 64)
    parsed = []
    woo = False
    for row in offers:
        need(
            type(row) is dict
            and row.get("@type") == "Offer"
            and row.get("priceCurrency") == "KRW"
        )
        need(
            not set(row).intersection(
                (
                    "lowPrice",
                    "highPrice",
                    "eligibleQuantity",
                    "itemOffered",
                    "validForMemberTier",
                    "eligibleCustomerType",
                    "eligibleRegion",
                )
            )
        )
        need(row.get("sku", sku) == sku)
        if woo_dates(row, clock):
            woo = True
        stock = row.get("availability")
        need(
            stock
            in (
                "https://schema.org/InStock",
                "https://schema.org/OutOfStock",
                "https://schema.org/PreOrder",
            )
        )
        a = when(row["validFrom"]) if "validFrom" in row else None
        b = when(row["validThrough"]) if "validThrough" in row else None
        need(not (a and b and a >= b))
        state = (
            "future" if a and clock < a else "expired" if b and clock >= b else "live"
        )
        parsed.append(
            (integer(row.get("price")), state, stock == "https://schema.org/InStock", a)
        )
    first, state, stock, _ = parsed[0]
    live = [r for r in parsed if r[1] == "live"]
    agreed = len(live) == 1 and live[0][0] == limit and live[0][2]
    risks = []
    if state != "live":
        risks.append("first_" + state)
    if first != limit:
        risks.append("first_price_mismatch")
    if not stock:
        risks.append("first_not_available")
    if not agreed:
        risks.append("check_current_terms")
    if len(offers) > 1:
        risks.append("multiple_offers")
    if woo:
        risks.append("date_only_not_used_for_timing")
    result = {
        "first_offer_price": first,
        "current_price": limit,
        "current_confirmed_in_input": agreed,
        "review": risks,
        "notify": False,
        "markup": "",
    }
    if approved_time is not None:
        approved = when(approved_time)
        need(
            agreed
            and approved > clock
            and (len(parsed) == 1 or any(r[3] == approved for r in parsed))
        )
        result["markup"] = block(sku, approved.strftime(ISO), "time", approved=True)
    return result


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("Arguments")


def main(args):
    cli = Parser(description=__doc__, allow_abbrev=False)
    cli.add_argument("file", type=Path, nargs="?")
    for key in ("sku", "current", "now", "approved-time"):
        cli.add_argument("--" + key)
    try:
        fields = [x.partition("=")[0] for x in args if x.startswith("--")]
        need(len(set(fields)) == len(fields))
        data = vars(cli.parse_args(args))
        path = data.pop("file")
        if path is None:
            need(not any(v is not None for v in data.values()))
            data.update(sku="LEAD-B", current=111000, now="2030-05-12T14:00:00+09:00")
            path = SAMPLE
        need(path.is_file())
        with path.open("rb") as f:
            result = audit(f.read(131073), **data)
    except (OSError, ValueError, RecursionError, OverflowError):
        print(
            "검사 보류 · 상품 번호, 현재가, 재고, 시각과 지원 형식을 확인하세요.",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
