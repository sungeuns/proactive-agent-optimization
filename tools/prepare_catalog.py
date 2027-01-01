"""Apply explicitly declared merchant policies to a public Product JSON-LD snapshot."""

import argparse
import json
import re
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 1 << 20
MAX_INTEGER = 2**53 - 1
MARKETS = {"KRW-KR-all-in": ("KRW", "KR"), "USD-US-all-in": ("USD", "US")}


class Invalid(ValueError):
    """Only fixed diagnostics, never input values or local paths."""


def zone_for(name):
    if not isinstance(name, str) or name in ("localtime", "posixrules"):
        raise Invalid("expected an explicit IANA time zone")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError, UnicodeError):
        raise Invalid("unknown IANA time zone") from None


def exclusive_end(day_text, zone_name):
    """Return the next local midnight, refusing DST gaps and repeated midnights."""
    if not isinstance(day_text, str) or not re.fullmatch(
        r"[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}", day_text
    ):
        raise Invalid("expected an exact YYYY-MM-DD expiry")
    zone = zone_for(zone_name)
    try:
        next_day = date.fromisoformat(day_text) + timedelta(days=1)
        midnight = datetime.combine(next_day, time())
        candidates = set()
        for fold in (0, 1):
            instant = midnight.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
            if instant.astimezone(zone).replace(tzinfo=None) == midnight:
                candidates.add(instant)
    except (OverflowError, ValueError):
        raise Invalid("invalid date or unsupported calendar boundary") from None
    if len(candidates) != 1:
        raise Invalid("ambiguous or nonexistent midnight")
    end = candidates.pop().astimezone(zone)
    offset = end.utcoffset()
    if abs(offset) > timedelta(hours=14) or offset % timedelta(minutes=1):
        raise Invalid("unsupported historical offset")
    return end.isoformat(timespec="seconds")


def unsigned(text):
    if not re.fullmatch(r"0|[1-9][0-9]{0,15}", text) or int(text) > MAX_INTEGER:
        raise Invalid("expected an unsigned safe integer")
    return int(text)


class DecimalToken:
    """Preserve source digits without first rounding them to binary floats."""

    def __init__(self, text):
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,15})\.[0-9]{1,2}", text):
            raise Invalid("expected exact decimal amounts without exponents")
        self.text = text


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid("duplicate JSON field")
        if isinstance(value, DecimalToken):
            if key not in ("price", "value"):
                raise Invalid("unexpected fractional number")
            value = value.text
        elif key in ("price", "value") and type(value) is int:
            value = str(value)
        result[key] = value
    return result


def products(block):
    if not isinstance(block, dict):
        raise Invalid("expected a Product or ProductGroup")
    if block.get("@type") == "ProductGroup":
        variants = block.get("hasVariant")
        if not isinstance(variants, list):
            variants = [variants]
        if not variants:
            raise Invalid("empty ProductGroup")
        return variants
    return [block]


def apply_policy(item, zone, price_instant, rate, currency, country):
    if not isinstance(item, dict) or item.get("@type") != "Product":
        raise Invalid("expected a Product")
    offer = item.get("offers")
    if not isinstance(offer, dict) or offer.get("@type") != "Offer":
        raise Invalid("expected one direct Offer per Product")
    if "priceValidUntil" in offer:
        if "validThrough" in offer:
            raise Invalid("conflicting expiry fields")
        expiry = offer.pop("priceValidUntil")
        if isinstance(expiry, str) and "T" in expiry:
            if not price_instant:
                raise Invalid("timestamp expiry requires --price-instant")
            # The shared reader validates the calendar and the explicit offset.
            offer["validThrough"] = expiry
        else:
            if zone is None:
                raise Invalid("date-only expiry requires --through-zone")
            offer["validThrough"] = exclusive_end(expiry, zone)
    if "validThrough" not in offer:
        raise Invalid("missing expiry")
    if "shippingDetails" not in offer:
        if rate is None:
            raise Invalid("missing shipping requires --fixed-shipping")
        offer["shippingDetails"] = {
            "@type": "OfferShippingDetails",
            "shippingDestination": {
                "@type": "DefinedRegion",
                "addressCountry": country,
            },
            "shippingRate": {
                "@type": "MonetaryAmount",
                "currency": currency,
                "value": rate,
            },
        }


# Check every SKU with the same decoder used at lookup time. No input strings
# become JavaScript code, command-line arguments or error output.
VALIDATE = """
const reader = require("./docs/offer.js");
const [policy, raw] = require("node:fs").readFileSync(0, "utf8").split("\\n");
const {currency, rate} = JSON.parse(policy);
const {blocks, observedAt} = reader.parse(raw);
if (reader.instant(observedAt) <= 0) process.exit(1);
const fixed = rate === null ? null : reader.product("test", {
  price:"1", shipping:rate, stock:true, until:observedAt
}, currency).offers.shippingDetails.shippingRate.value;
for (const block of blocks) {
  const items = block["@type"] === "ProductGroup" ? [block.hasVariant].flat() : [block];
  for (const {sku} of items) {
    const q = reader.inspect(blocks, sku, observedAt, currency);
    if (q.issues.some(issue => issue !== "expired") || !q.total || q.end <= 0 ||
        (fixed !== null && reader.major(q.shipping,currency) !== fixed)) process.exit(1);
  }
}
process.stdout.write("ok");
"""


def prepare(
    raw,
    *,
    version,
    observed_at,
    scope,
    through_zone=None,
    fixed_shipping=None,
    price_instant=False,
):
    if len(raw) > LIMIT:
        raise Invalid("input exceeds 1 MiB")
    if type(version) is not int or not 0 < version <= MAX_INTEGER:
        raise Invalid("expected a positive safe integer revision")
    if scope not in MARKETS:
        raise Invalid("expected an explicit market scope")
    if type(price_instant) is not bool:
        raise Invalid("expected an explicit boolean for price_instant")
    if fixed_shipping is not None and (
        not isinstance(fixed_shipping, str) or not 1 <= len(fixed_shipping) <= 19
    ):
        raise Invalid("supply a bounded fixed shipping amount as text")
    if through_zone is not None:
        zone_for(through_zone)
    currency, country = MARKETS[scope]
    data = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique_fields,
        parse_int=unsigned,
        parse_float=DecimalToken,
        parse_constant=DecimalToken,
    )
    blocks = data if isinstance(data, list) else [data]
    if not 1 <= len(blocks) <= 32:
        raise Invalid("expected 1 to 32 blocks")
    for block in blocks:
        for item in products(block):
            apply_policy(
                item, through_zone, price_instant, fixed_shipping, currency, country
            )
    doc = {
        "version": version,
        "observedAt": observed_at,
        "scope": scope,
        "blocks": blocks,
    }
    encoded = (
        json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    )
    if len(encoded) > LIMIT:
        raise Invalid("output exceeds 1 MiB")
    policy = json.dumps({"currency": currency, "rate": fixed_shipping}).encode()
    check = subprocess.run(
        ["node", "-e", VALIDATE],
        cwd=ROOT,
        input=policy + b"\n" + encoded,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if check.returncode or check.stdout != b"ok":
        raise Invalid(
            "unsupported or conflicting product, time, amount or shipping terms"
        )
    return encoded


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See tools/prepare_catalog.py --help.\n")


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error("repeated option")
        setattr(namespace, self.dest, values)


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("source", help="local UTF-8 JSON file or - for standard input")
    parser.add_argument("--version", type=unsigned, action=Once, required=True)
    parser.add_argument(
        "--observed-at", action=Once, required=True, help="ISO time with offset"
    )
    parser.add_argument("--scope", choices=MARKETS, action=Once, required=True)
    parser.add_argument(
        "--through-zone", action=Once, help="IANA zone for inclusive date-only expiries"
    )
    parser.add_argument(
        "--price-instant",
        action="store_true",
        help="treat a zoned priceValidUntil timestamp as an exclusive end",
    )
    parser.add_argument(
        "--fixed-shipping", action=Once, help="unconditional shipping in major units"
    )
    options = vars(parser.parse_args())
    source = options.pop("source")
    try:
        if source == "-":
            raw = sys.stdin.buffer.read(LIMIT + 1)
        else:
            with Path(source).open("rb") as stream:
                raw = stream.read(LIMIT + 1)
        sys.stdout.buffer.write(prepare(raw, **options))
    except Invalid as exc:
        parser.exit(2, f"Catalog rejected ({exc}).\n")
    except (OSError, ValueError, RecursionError, TypeError, subprocess.SubprocessError):
        parser.exit(2, "Catalog rejected. Check UTF-8 JSON, local input and Node.js.\n")


if __name__ == "__main__":
    main()
