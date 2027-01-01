"""Build and verify one line of public sale terms. No HTML execution or network."""

import argparse
import json
import re
import sys
from pathlib import Path

from .sale_times import Invalid, iso, parse_time, require

STAMP = re.compile(
    r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:Z|[+-][0-9]{2}:[0-9]{2})"
)
SKU = re.compile(r"[A-Z0-9]{1,16}(?:-[A-Z0-9]{1,16}){0,3}")


def parts(sku, price, until):
    require(
        isinstance(sku, str) and len(sku) <= 48 and SKU.fullmatch(sku),
        "Check the public SKU.",
    )
    require(
        type(price) is int and 1 <= price < 10**12,
        "Expected a positive whole KRW price.",
    )
    require(
        isinstance(until, str) and STAMP.fullmatch(until),
        "Give the exclusive deadline to the second, with offset.",
    )
    utc = iso(parse_time(until))
    require(STAMP.fullmatch(utc), "UTC must stay within 2000–2099.")
    offer = {
        "@type": "Offer",
        "price": str(price),
        "priceCurrency": "KRW",
        "availability": "https://schema.org/InStock",
        "validThrough": utc,
    }
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": sku,
        "offers": offer,
    }
    code = json.dumps(data, separators=(",", ":"))
    return {
        "line": f"SKU {sku} | KRW {price} | Ends {utc}",
        "time_open": f'<time datetime="{utc}">',
        "script": f'<script type="application/ld+json">{code}</script>',
    }


def review_line(sku, until, review):
    """A separate suggestion to obtain a new quote. No private terms or permission."""
    parts(sku, 1, until)
    require(
        isinstance(review, str) and STAMP.fullmatch(review),
        "Give the shipping review to the second, with offset.",
    )
    when = parse_time(review)
    require(
        when < parse_time(until) and STAMP.fullmatch(iso(when)),
        "Check shipping before the public end time.",
    )
    return f"SKU {sku} | Check shipping at {iso(when)}"


def note(sku, price, until, *, review=None):
    line = parts(sku, price, until)["line"]
    extra = ""
    if review is not None:
        prefix, stamp = review_line(sku, until, review).rsplit(" ", 1)
        extra = f'<p>{prefix} <time datetime="{stamp}">{stamp}</time></p>'
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Sale terms</title></head><body><main><article><h1>Sale terms</h1>"
        f"<p>{line}</p>{extra}<p>Public item price only. Confirm stock, shipping, discounts and total before checkout.</p>"
        "</article></main></body></html>"
    )


def verify_text(text, expected, *, review=None):
    """Check a complete plain-text extraction against the prepared line only."""
    require(
        isinstance(text, str) and 0 < len(text.encode("utf-8")) <= 65536,
        "Check the text size.",
    )
    lines = [
        s.strip()
        for s in text.splitlines()
        if re.match(r"^\s*SKU\s.*\|\s*(?:KRW|Ends)\b", s, re.IGNORECASE)
    ]
    require(
        lines == [expected],
        "Expected exactly one matching SKU line. Check the extraction and terms.",
    )
    hints = [
        s.strip()
        for s in text.splitlines()
        if re.match(r"^\s*SKU\s.*\|\s*Check\s+shipping\b", s, re.IGNORECASE)
    ]
    require(
        hints == ([] if review is None else [review]),
        "Check the number and value of shipping review hints.",
    )


def verify_sources(text, html, sku, price, until, *, review=None):
    """Match the complete text and HTML alternatives before any reader truncation."""
    line = parts(sku, price, until)["line"]
    hint = None if review is None else review_line(sku, until, review)
    verify_text(text, line, review=hint)
    expected = [line, hint] if hint else [line]
    lines = text.replace("\r\n", "\n").split("\n")
    require(lines[: len(expected)] == expected)
    require(
        not any(
            re.search(r"\bSKU\b", s, re.IGNORECASE | re.ASCII)
            for s in lines[len(expected) :]
        )
    )
    require(isinstance(html, str) and len(html.encode("utf8")) <= 65536)
    require(html.strip() == note(sku, price, until, review=review))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("sku")
    parser.add_argument("price")
    parser.add_argument("until")
    parser.add_argument(
        "--shipping-review", help="optional public time to recheck shipping"
    )
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument(
        "--html", action="store_true", help="emit a short standalone public notice"
    )
    choice.add_argument(
        "--preflight",
        type=Path,
        nargs=2,
        metavar=("TEXT", "HTML"),
        help="check both full synthetic sources against the generated notice",
    )
    choice.add_argument(
        "--receipt",
        type=Path,
        help="plain-text reader output from an approved synthetic test",
    )
    args = parser.parse_args()
    try:
        require(re.fullmatch("[1-9][0-9]{0,11}", args.price), "Use whole KRW.")
        snippets = parts(args.sku, int(args.price), args.until)
        review = None
        if args.shipping_review is not None:
            review = review_line(args.sku, args.until, args.shipping_review)
        if args.html:
            print(
                note(args.sku, int(args.price), args.until, review=args.shipping_review)
            )
        elif args.preflight:
            originals = []
            for path in args.preflight:
                with path.open("rb") as f:
                    originals.append(f.read(65537).decode("utf8"))
            verify_sources(
                *originals,
                args.sku,
                int(args.price),
                args.until,
                review=args.shipping_review,
            )
            print(
                "Both complete test sources match. Delivery and eligibility remain unverified."
            )
        elif args.receipt:
            with args.receipt.open("rb") as f:
                raw = f.read(65537)
            verify_text(raw.decode("utf8"), snippets["line"], review=review)
            print(
                "Exact line found. Verify origin, other terms, stock, checkout and time separately."
            )
        else:
            print(snippets["line"])
            if review is not None:
                print(review)
    except (Invalid, OSError, UnicodeError):
        print(
            "Check public SKU, KRW, end, shipping time and complete test sources.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
