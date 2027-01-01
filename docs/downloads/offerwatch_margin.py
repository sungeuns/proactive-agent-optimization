"""OfferWatch | Check time left on one saved WooCommerce offer. Python 3.11+."""

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from html.parser import HTMLParser

MAX_BYTES = 2 * 1024 * 1024
CONTEXTS = ("https://schema.org", "https://schema.org/")
INSTANT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,3})?(?:Z|[+-][0-9]{2}:[0-5][0-9])"
)


class Hold(ValueError):
    """Only fixed reason codes may be printed. Never include page contents."""


def require(ok, reason):
    if not ok:
        raise Hold(reason)


def instant(value, field):
    if (
        isinstance(value, str)
        and INSTANT.fullmatch(value)
        and not value.endswith("-00:00")
    ):
        try:
            stamp = datetime.fromisoformat(value)
            if abs(stamp.utcoffset()) <= timedelta(hours=14):
                return stamp
        except ValueError:
            pass
    raise Hold("need_precise_" + field)


class Scripts(HTMLParser):
    """Read inline data only. No browser, network, evaluation or file resolution."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.ignored = []
        self.blocks = []
        self.active = False

    def handle_starttag(self, tag, attrs):
        if tag in ("template", "noscript", "textarea", "title", "iframe", "xmp"):
            self.ignored.append(tag)
        if tag == "script" and not self.ignored:
            types = [(v or "").strip().lower() for k, v in attrs if k == "type"]
            require(len(types) <= 1, "ambiguous_script")
            if types == ["application/ld+json"]:
                require(all(k != "src" for k, _ in attrs), "external_script")
                require(len(self.blocks) < 32, "too_many_scripts")
                self.blocks.append([])
                self.active = True

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False
        if self.ignored and self.ignored[-1] == tag:
            self.ignored.pop()

    def handle_data(self, data):
        if self.active:
            self.blocks[-1].append(data)


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate_key")
    return obj


def invalid_number(_):
    raise Hold("invalid_number")


def offer_for(raw, sku):
    require(0 < len(raw) <= MAX_BYTES, "check_input_size")
    require(sku and sku == sku.strip() and sku.isprintable(), "invalid_sku")
    text = raw.decode("utf-8-sig").strip()
    blocks = [text]
    if text.startswith("<"):
        parser = Scripts()
        parser.feed(text)
        parser.close()
        require(not parser.active and not parser.ignored, "incomplete_html")
        blocks = ["".join(parts) for parts in parser.blocks]

    products = []
    for block in blocks:
        root = json.loads(
            block, object_pairs_hook=unique, parse_constant=invalid_number
        )
        require(
            isinstance(root, dict) and root.get("@context") in CONTEXTS,
            "need_schema_context",
        )
        if "@graph" in root:
            require(set(root) == {"@context", "@graph"}, "unsupported_graph")
        nodes = root.get("@graph", [root])
        require(isinstance(nodes, list), "unsupported_graph")
        for node in nodes:
            require(
                isinstance(node, dict) and "@graph" not in node, "unsupported_graph"
            )
            require(
                node.get("@context", root["@context"]) in CONTEXTS,
                "unsupported_context",
            )
            kind = node.get("@type")
            require(
                isinstance(kind, str) and kind.isascii() and kind.isalpha(),
                "unsupported_type",
            )
            require(kind not in ("ProductGroup", "ProductModel"), "variant_product")
            if kind == "Product" and node.get("sku") == sku:
                products.append(node)
    require(products, "sku_not_found")
    require(len(products) == 1, "ambiguous_product")
    product = products[0]
    require(
        not {"isVariantOf", "inProductGroupWithID", "hasVariant"} & product.keys(),
        "variant_product",
    )
    offers = product.get("offers")
    if isinstance(offers, list):
        require(len(offers) == 1, "need_one_offer")
        offers = offers[0]
    require(
        isinstance(offers, dict) and offers.get("@type") == "Offer", "need_direct_offer"
    )
    require(offers.get("@context", CONTEXTS[0]) in CONTEXTS, "unsupported_context")
    require(offers.get("sku", sku) == sku, "offer_sku_conflict")
    return offers


def probe(raw, sku, at, margin_ms=550):
    """A time-only filter. A pass still requires fresh, independent checks."""
    require(type(margin_ms) is int and margin_ms >= 0, "invalid_margin")
    now = instant(at, "at")
    offer = offer_for(raw, sku)
    require("validThrough" in offer, "missing_offer_validThrough")
    end = instant(offer["validThrough"], "offer_validThrough")
    start = (
        instant(offer["validFrom"], "offer_validFrom") if "validFrom" in offer else None
    )
    require(start is None or start < end, "invalid_interval")
    remaining = (end - now) // timedelta(milliseconds=1)
    if start is not None and start > now:
        status = "not_started"
    elif remaining <= 0:
        status = "expired"
    elif remaining <= margin_ms:
        status = "too_close"
    else:
        status = "time_to_recheck"
    return {
        "status": status,
        "offer_validThrough": offer["validThrough"],
        "at": at,
        "remaining_ms": remaining,
        "margin_ms": margin_ms,
    }


def demo(margin_ms):
    page = b"""{"@context":"https://schema.org/","@type":"Product","sku":"CL-01",
        "offers":[{"@type":"Offer","validThrough":"2027-01-01T12:00:01+09:00"}]}"""
    return {
        "demo": True,
        "checks": [
            probe(page, "CL-01", "2027-01-01T03:00:00." + ms + "Z", margin_ms)
            for ms in ("449", "450")
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--demo", action="store_true", help="Try two built-in timing examples"
    )
    parser.add_argument("--sku", help="Exact product SKU from HTML or JSON-LD on stdin")
    parser.add_argument(
        "--at", help="Signal processing time, e.g. 2027-01-01T03:00:00.450Z"
    )
    parser.add_argument(
        "--margin-ms",
        type=int,
        default=550,
        help="Require strictly more milliseconds than this (default 550)",
    )
    args = parser.parse_args()
    if args.demo:
        if args.sku is not None or args.at is not None:
            parser.error("--demo cannot be combined with --sku or --at")
    elif not args.sku or not args.at:
        parser.error(
            "use --demo or supply both --sku and --at with a saved page on stdin"
        )
    try:
        if args.demo:
            result = demo(args.margin_ms)
        else:
            result = probe(
                sys.stdin.buffer.read(MAX_BYTES + 1), args.sku, args.at, args.margin_ms
            )
    except Hold as exc:
        result = {"status": "hold", "reason": str(exc)}
    except (ValueError, RecursionError, OSError, AssertionError, OverflowError):
        result = {"status": "hold", "reason": "unreadable_page"}
    print(json.dumps(result, indent=2))
    return 2 if result.get("status") == "hold" else 0


if __name__ == "__main__":
    sys.exit(main())
