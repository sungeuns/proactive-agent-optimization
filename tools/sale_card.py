"""Create and inspect one public sale notice. Offline, script-free by default."""

import argparse
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

from .sale_times import Invalid, invalid_number, iso, parse_time, require, unique

FIELDS = ("sku", "identifier", "price", "priceCurrency", "validFrom", "validThrough")
STYLES = ("plain", "micro", "jsonld", "labels", "both")
PUBLIC_STYLES = (*STYLES, "cue")
LAYOUTS = {
    "ko": (("상품", "행사", "할인가", "통화", "시작", "마감"), (0, 1, 2, 3, 4, 5)),
    "revised": (
        ("품번", "행사번호", "판매가", "화폐", "적용일", "종료일"),
        (2, 3, 5, 4, 1, 0),
    ),
    "en": (("Item", "Sale", "Price", "Currency", "From", "Until"), (1, 0, 4, 5, 3, 2)),
    "ja": (("品番", "企画", "価格", "通貨", "開始", "終了"), (3, 2, 0, 1, 5, 4)),
}
LIMIT = 8192


def validate(fields):
    require(type(fields) is dict and fields.keys() == set(FIELDS))
    require(all(type(v) is str for v in fields.values()))
    for field in ("sku", "identifier"):
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}", fields[field]))
    require(
        re.fullmatch("[1-9][0-9]{0,11}", fields["price"])
        and fields["priceCurrency"] == "KRW"
    )
    for key in ("validFrom", "validThrough"):
        value = fields[key]
        require(
            re.fullmatch(
                r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value
            )
        )
        require(iso(parse_time(value)) == value)
    require(fields["validFrom"] < fields["validThrough"])
    return fields


def structured(fields):
    return {"@context": "https://schema.org", "@type": "Offer", **fields}


def layout_parts(layout, cue):
    labels, order = LAYOUTS[layout]
    # Keep a fixed-width token at the end if the last price could be clipped.
    if layout == "en" and cue:
        order = (*order[:-2], 2, 3)
    return labels, order


def render(fields, style="both", layout="ko"):
    validate(fields)
    require(style in PUBLIC_STYLES and layout in LAYOUTS)
    names, order = layout_parts(layout, style == "cue")
    micro = style in ("micro", "both")
    custom = style in ("labels", "both")
    scope = ' itemscope itemtype="https://schema.org/Offer"' if micro else ""
    if custom:
        scope += ' data-ow-card="1"'
    out = []
    for i in order:
        name = FIELDS[i]
        tag = "time" if i >= 4 else "span"
        attr = f' itemprop="{name}"' if micro else ""
        if custom:
            attr += f' data-ow-field="{name}"'
        cue = "#" if i == 1 and style == "cue" else ""
        out.append(f"{names[i]} {cue}<{tag}{attr}>{fields[name]}</{tag}>")
    raw = f"<p{scope}>" + " · ".join(out) + "</p>"
    if style == "jsonld":
        raw += (
            '\n<script type="application/ld+json">'
            + json.dumps(structured(fields), separators=(",", ":"))
            + "</script>"
        )
    return raw


class Card(HTMLParser):
    """Small public profile. Reject unknown markup, aliases and competing values."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.items = []
        self.gaps = [""]
        self.root = None
        self.script = None

    def handle_starttag(self, tag, attrs):
        require(len(attrs) == len(dict(attrs)))
        data = dict(attrs)
        if tag == "p":
            require(not self.stack and self.root is None)
            require(set(data) <= {"itemscope", "itemtype", "data-ow-card"})
            self.root = data
        elif tag == "script":
            require(
                not self.stack
                and self.root is not None
                and self.script is None
                and data == {"type": "application/ld+json"}
            )
            self.script = ""
        else:
            require(
                tag in ("span", "time")
                and self.stack == ["p"]
                and set(data) <= {"itemprop", "data-ow-field"}
            )
            self.items.append([tag, data, ""])
            self.gaps.append("")
        self.stack.append(tag)

    def handle_endtag(self, tag):
        require(self.stack and self.stack.pop() == tag)

    def handle_data(self, data):
        if not self.stack:
            require(not data.strip())
        elif self.stack[-1] == "p":
            self.gaps[-1] += data
        elif self.stack[-1] == "script":
            self.script += data
        else:
            self.items[-1][2] += data


def parse(raw):
    require(type(raw) is str and len(raw.encode("utf-8")) <= LIMIT)
    require("<!" not in raw and "<?" not in raw and "&" not in raw)
    # WordPress auto-paragraphs can wrap the otherwise isolated JSON-LD block.
    raw = re.sub(
        r'<p>(<script type="application/ld\+json">[^<]*</script>)</p>\s*$', r"\1", raw
    )
    parser = Card()
    parser.feed(raw)
    parser.close()
    require(not parser.stack and parser.root is not None and len(parser.items) == 6)
    require(not parser.gaps[-1].strip())
    return parser


def text_only(card, known):
    # The control reads just the visible sentence. It never uses field attributes.
    visible = "".join(
        g + v for g, (_, _, v) in zip(card.gaps[:-1], card.items, strict=True)
    )
    return from_text(visible, known)


def from_text(visible, known=LAYOUTS):
    """A matching public sentence conveys facts only, never proof of original markup."""
    require(type(visible) is str and len(visible.encode("utf-8")) <= LIMIT)
    pairs = visible.strip().split(" · ")
    for layout in known:
        names, order = layout_parts(layout, "#" in visible)
        prefixes = [names[i] + " " for i in order]
        if len(pairs) == 6 and all(
            p.startswith(k) for p, k in zip(pairs, prefixes, strict=True)
        ):
            return validate(
                {
                    FIELDS[i]: p[len(k) :].removeprefix("#") if i == 1 else p[len(k) :]
                    for i, p, k in zip(order, pairs, prefixes, strict=True)
                }
            )
    raise Invalid("Unknown text.")


def annotated(card, marker):
    if marker == "itemprop":
        require(
            card.root.get("itemtype") == "https://schema.org/Offer"
            and "itemscope" in card.root
        )
    else:
        require(card.root.get("data-ow-card") == "1")
    fields = {}
    for tag, attrs, value in card.items:
        name = attrs.get(marker)
        require(name in FIELDS and name not in fields)
        require((tag == "time") == name.startswith("valid"))
        fields[name] = value
    return validate(fields)


def inspect_card(raw, mode="auto"):
    card = parse(raw)
    if mode in ("fixed", "all"):
        return text_only(card, ("ko",) if mode == "fixed" else LAYOUTS)
    if mode == "micro":
        return annotated(card, "itemprop")
    if mode == "labels":
        return annotated(card, "data-ow-field")
    if mode == "jsonld":
        require(card.script is not None)
        payload = json.loads(card.script, object_pairs_hook=unique)
        require(
            type(payload) is dict
            and set(payload) == set(FIELDS) | {"@context", "@type"}
        )
        result = validate({k: payload[k] for k in FIELDS})
        require(
            payload == structured(result)
            and sorted(result.values()) == sorted(i[2] for i in card.items)
        )
        return result
    require(mode == "auto")
    # For user-provided HTML accept only the four published sentence layouts.
    # Every available machine description must agree with that visible sentence.
    result = text_only(card, LAYOUTS)
    if card.script is not None:
        require(inspect_card(raw, "jsonld") == result)
    for marker, root in (
        ("itemprop", ("itemtype", "itemscope")),
        ("data-ow-field", ("data-ow-card",)),
    ):
        if any(k in card.root for k in root) or any(marker in i[1] for i in card.items):
            require(annotated(card, marker) == result)
    return result


def public_file(path):
    require(path.is_file())
    with path.open("rb") as source:
        raw = source.read(LIMIT + 1)
    require(len(raw) <= LIMIT)
    return raw.decode("utf-8")


def compare(original, returned):
    baseline = inspect_card(original)
    if returned.lstrip().startswith("<"):
        latest = inspect_card(returned)
        markup = "html"
    else:
        latest = from_text(returned)
        markup = "unknown"
    changed = [k for k in FIELDS if baseline[k] != latest[k]]
    return {"match": not changed, "changed": changed, "markup": markup}


def store_review(raw, product_id, sku, end=None):
    """Compare one public Store API product snapshot with its own sale paragraph."""
    require(type(raw) is str and len(raw.encode()) <= LIMIT)
    listing = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_number)
    require(type(listing) is dict and type(product_id) is int and product_id > 0)
    require(type(listing.get("id")) is int and listing["id"] == product_id)
    require(listing.get("sku") == sku and type(listing.get("description")) is str)
    require(listing.get("type", "simple") == "simple")
    notice = inspect_card(listing["description"])
    require(notice["sku"] == sku)
    prices = listing.get("prices")
    require(type(prices) is dict and prices.get("currency_code") == "KRW")
    require(
        type(prices.get("currency_minor_unit")) is int
        and prices["currency_minor_unit"] == 0
    )
    require(type(listing.get("on_sale")) is bool)
    price = prices.get("price")
    require(type(price) is str and re.fullmatch("[1-9][0-9]{0,11}", price))
    differences = []
    if price != notice["price"]:
        differences.append("price")
    if listing["on_sale"] is False or prices.get("sale_price") != price:
        differences.append("sale")
    if any(listing.get(k, True) is not True for k in ("is_in_stock", "is_purchasable")):
        differences.append("availability")
    if end is not None:
        require("." not in end)
        if iso(parse_time(end)) != notice["validThrough"]:
            differences.append("validThrough")
    return {
        "notice_price": notice["price"],
        "store_price": price,
        "differences": differences,
        "end_source": "missing" if end is None else "operator",
        "needs_live_check": True,
    }


def cue_pattern(fields, example):
    """Bind a single visible # to the reviewed ID before locating the price."""
    from . import sale_pair

    text = sale_pair.line(example)
    require(text.count("#") == 1)
    pos = text.index("#") + 1
    require(text.startswith(fields["identifier"], pos))
    end = pos + len(fields["identifier"])
    require(not re.match("[A-Za-z0-9_-]", text[end:]))
    spans = [(pos, end, "identifier")]
    mask = text[:pos] + "\0" * (end - pos) + text[end:]
    for key in ("validFrom", "validThrough", "priceCurrency", "sku", "price"):
        value = fields[key]
        start = mask.find(value)
        require(start >= 0 and mask.find(value, start + 1) == -1)
        stop = start + len(value)
        spans.append((start, stop, key))
        mask = mask[:start] + "\0" * len(value) + mask[stop:]
    require(not any(c.isdigit() for c in mask))
    order, gaps = [], []
    last = 0
    for start, stop, key in sorted(spans):
        gaps.append(text[last:start])
        order.append(key)
        last = stop
    return sale_pair.checked(fields, order, gaps + [text[last:]])


def reread(original, example, current, *, cue_text=False):
    """Only a reviewed complete first example can establish the position of a field."""
    from . import sale_pair

    fields = inspect_card(original)
    if cue_text:
        pattern = cue_pattern(fields, example)
    elif example.startswith("<") and "#" in example:
        paragraph = sale_pair.unpack(example)
        require(example.count("#") == 1)
        by_value = {v: k for k, v in fields.items() if k != "identifier"}
        require(len(by_value) == 5)
        roles = [
            "identifier" if paragraph.gaps[i].endswith("#") else by_value.get(v)
            for i, (_, _, v) in enumerate(paragraph.items)
        ]
        pattern = sale_pair.checked(fields, roles, paragraph.gaps)
        require(
            example.removesuffix("\n").removesuffix("\r")
            == pattern.mark(fields, "plain")
        )
    elif example.startswith("<"):
        pattern, facts = sale_pair.marked(example)
        require(fields == facts)
    else:
        pattern = sale_pair.fit(fields, example)
    # A clipped trailing integer or identifier could still look valid.
    require(pattern.order[-1] not in ("price", "identifier") or pattern.gaps[-1])
    fresh = pattern.read(current)
    return {
        "public_offer": fresh,
        "changed": [k for k in FIELDS if fields[k] != fresh[k]],
        "same_campaign_label": fields["identifier"] == fresh["identifier"],
        "needs_live_check": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser(
        "create",
        description="Use a new public sale label of 1–40 lowercase ASCII letters, numbers or hyphens, starting with a letter or number.",
    )
    create.add_argument("sku")
    create.add_argument("sale")
    create.add_argument("price")
    create.add_argument("start")
    create.add_argument("end")
    create.add_argument("--layout", choices=LAYOUTS, default="ko")
    create.add_argument("--style", choices=PUBLIC_STYLES, default="both")
    commands.add_parser("text").add_argument("notice", type=Path)
    agenda = commands.add_parser(
        "wake", help="plan up to three checks of one approved notice"
    )
    agenda.add_argument("original", type=Path)
    agenda.add_argument("--now", required=True, help="current time with UTC offset")
    agenda.add_argument(
        "--expires", required=True, help="permission end with UTC offset"
    )
    agenda.add_argument(
        "--lead", type=int, default=60, help="seconds to leave for purchase"
    )
    agenda.add_argument(
        "--reserve",
        type=int,
        default=2,
        help="seconds to reserve for checking and display",
    )
    agenda.add_argument("--checks", type=int, choices=(1, 2, 3), default=2)
    review = commands.add_parser("check")
    review.add_argument("notice", type=Path)
    compare_cmd = commands.add_parser(
        "compare",
        help="compare a trusted original with a saved notice or extracted sentence",
    )
    compare_cmd.add_argument("original", type=Path)
    compare_cmd.add_argument("returned", type=Path)
    read_cmd = commands.add_parser(
        "reread", help="apply one reviewed sentence to the next, complete sentence"
    )
    read_cmd.add_argument("original", type=Path)
    read_cmd.add_argument("reviewed", type=Path)
    read_cmd.add_argument("current", type=Path)
    read_cmd.add_argument(
        "--cue-text",
        action="store_true",
        help="reviewed first sentence uses # immediately before the sale ID",
    )
    store_cmd = commands.add_parser(
        "store", help="compare a public WooCommerce product with its sale paragraph"
    )
    store_cmd.add_argument("listing", type=Path)
    store_cmd.add_argument("product_id", type=int)
    store_cmd.add_argument("sku")
    store_cmd.add_argument(
        "--end", help="independently verified exclusive sale end, including UTC offset"
    )
    args = parser.parse_args()
    try:
        if args.action == "create":
            require(re.fullmatch("[a-z0-9][a-z0-9-]{0,39}", args.sale))
            require("." not in args.start and "." not in args.end)
            print(
                render(
                    dict(
                        zip(
                            FIELDS,
                            (
                                args.sku,
                                args.sale,
                                args.price,
                                "KRW",
                                iso(parse_time(args.start)),
                                iso(parse_time(args.end)),
                            ),
                            strict=True,
                        )
                    ),
                    args.style,
                    args.layout,
                )
            )
        elif args.action == "wake":
            from .sale_wake import schedule

            fields = inspect_card(public_file(args.original))
            result = schedule(
                fields["validFrom"],
                fields["validThrough"],
                args.now,
                args.expires,
                lead=args.lead,
                reserve=args.reserve,
                checks=args.checks,
            )
            print(
                json.dumps(
                    {"sku": fields["sku"], "identifier": fields["identifier"], **result}
                )
            )
            if not result["review_at"]:
                raise SystemExit(3)
        elif args.action == "store":
            report = store_review(
                public_file(args.listing), args.product_id, args.sku, args.end
            )
            print(json.dumps(report))
            if report["differences"]:
                raise SystemExit(2)
            if report["end_source"] == "missing":
                raise SystemExit(3)
        elif args.action == "reread":
            print(
                json.dumps(
                    reread(
                        public_file(args.original),
                        public_file(args.reviewed),
                        public_file(args.current),
                        cue_text=args.cue_text,
                    )
                )
            )
        elif args.action == "compare":
            report = compare(public_file(args.original), public_file(args.returned))
            print(json.dumps(report))
            if not report["match"]:
                raise SystemExit(2)
        else:
            notice = public_file(args.notice)
            if args.action == "text":
                print(
                    json.dumps({"public_offer": from_text(notice), "markup": "unknown"})
                )
                return
            values = inspect_card(notice)
            methods = []
            for method in ("fixed", "all", "micro", "labels", "jsonld"):
                try:
                    if inspect_card(notice, method) == values:
                        methods.append(method)
                except Invalid:
                    pass
            print(
                json.dumps(
                    {
                        "public_offer": values,
                        "readers": methods,
                        "cart_label_compatible": bool(
                            re.fullmatch(
                                "[a-z0-9][a-z0-9-]{0,39}", values["identifier"]
                            )
                        ),
                    }
                )
            )
    except (ValueError, OSError, OverflowError, RecursionError):
        sys.exit(
            "Cannot verify this offer. Check the six public fields, labels, times and markup."
        )


if __name__ == "__main__":
    main()
