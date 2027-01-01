"""Read the OfferWatch demo card dialect from stdin. No URL, DOM or script execution."""

import argparse
import json
import re
import sys
from html.parser import HTMLParser

MAX_BYTES = 64 * 1024
MAX_TIME = 4_102_444_800_000
MAX_AMOUNT = 99_999_999_999
SKU = re.compile(r"[a-zA-Z0-9_.-]{1,64}")
PRICE = re.compile(r"([1-9][0-9]{0,10}|[1-9][0-9]{0,2}(?:,[0-9]{3}){1,3}) *(?:KRW|원)")
FIELDS = {"h2", "h3", "p"}
INLINE = {"span", "b", "strong", "em", "small"}
WRAPS = {"html", "head", "body", "main", "section", "div"}


def check(ok, reason="format"):
    if not ok:
        raise ValueError(reason)


def integer(x, maximum, minimum=1):
    check(type(x) is int and minimum <= x <= maximum, "range")


def decimal(s):
    check(re.fullmatch(r"0|[1-9][0-9]{0,12}", s), "number")
    return int(s)


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), "duplicate")
    return obj


class Catalog(HTMLParser):
    """Collect text by field and inert JSON blocks. Interpret the two copies separately."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.articles = []
        self.scripts = []
        self.text = []

    def handle_starttag(self, tag, attrs):
        parent = self.stack[-1] if self.stack else None
        check(len(self.stack) < 16)
        options = unique(attrs)
        if tag == "script":
            check(parent in WRAPS or parent is None)
            check(options == {"type": "application/ld+json"}, "script")
        elif tag == "meta":
            check((not parent or parent == "head") and options == {"charset": "utf-8"})
            return
        else:
            check(set(options) <= {"class", "id", "lang"}, "attribute")
            if tag in WRAPS | {"article", "title"}:
                check(parent in WRAPS or parent is None)
                if tag == "article":
                    self.articles.append([])
            elif tag in FIELDS:
                check(parent == "article")
            else:
                check(tag in INLINE and parent in FIELDS | INLINE)
        if tag not in INLINE:
            self.text = []
        self.stack.append(tag)

    def handle_data(self, data):
        if self.stack and self.stack[-1] in FIELDS | INLINE | {"title", "script"}:
            self.text.append(data)
        else:
            check(not data.strip(), "text")

    def handle_endtag(self, tag):
        check(self.stack and self.stack.pop() == tag, "nesting")
        if tag in FIELDS:
            value = " ".join("".join(self.text).split())
            self.articles[-1].append((tag, value))
        elif tag == "script":
            self.scripts.append("".join(self.text))

    def handle_decl(self, decl):
        check(decl.lower() == "doctype html" and not self.stack)

    def handle_pi(self, data):
        raise ValueError("format")

    def unknown_decl(self, data):
        raise ValueError("format")


def visible(fields):
    pairs = []
    for tag, text in fields:
        if tag in {"h2", "h3"}:
            pairs.append(("sku", text))
        elif price := PRICE.fullmatch(text):
            pairs.append(("unit", decimal(price[1].replace(",", ""))))
        elif text.startswith("End "):
            pairs.append(("end", decimal(text[4:])))
        elif text.startswith("Regular "):
            tokens = text.split()
            check(len(tokens) == 3, "history")
            pairs.append(("observed", decimal(tokens[1])))
            pairs.append(("regular", decimal(tokens[2])))
        else:
            raise ValueError("field")
    return unique(pairs)


def machine(raw):
    item = json.loads(raw, object_pairs_hook=unique)
    keys = {"@context", "@type", "sku", "offers", "additionalProperty"}
    check(type(item) is dict and item.keys() == keys, "product")
    check(item["@context"] == "https://schema.org" and item["@type"] == "Product")
    offer = item["offers"]
    check(type(offer) is dict and offer.keys() == {"@type", "priceCurrency", "price"})
    check(offer["@type"] == "Offer" and offer["priceCurrency"] == "KRW", "offer")
    props = item["additionalProperty"]
    check(type(props) is list and len(props) in {1, 3}, "properties")
    pairs = [("sku", item["sku"]), ("unit", offer["price"])]
    for prop in props:
        check(type(prop) is dict and prop.keys() == {"@type", "name", "value"})
        check(
            prop["@type"] == "PropertyValue"
            and prop["name"] in ("End", "Observed", "Regular")
        )
        pairs.append((prop["name"].lower(), prop["value"]))
    return unique(pairs)


def index(records, count):
    result = {}
    for record in records:
        check({"sku", "unit", "end"} <= record.keys(), "required")
        sku, unit, end = record["sku"], record["unit"], record["end"]
        check(isinstance(sku, str) and SKU.fullmatch(sku) and sku not in result, "sku")
        integer(unit, MAX_AMOUNT)
        integer(end, MAX_TIME)
        pair = None
        if "observed" in record or "regular" in record:
            check("observed" in record and "regular" in record, "history")
            stamp, prior = record["observed"], record["regular"]
            integer(stamp, MAX_TIME, 0)
            integer(prior, MAX_AMOUNT, 0)
            check(
                (stamp == prior == 0) or (0 < stamp < end and unit < prior), "history"
            )
            pair = (stamp, prior)
        result[sku] = (unit, end, pair)
    check(len(result) == count, "count")
    return result


def _read(text, count=8, source="merge"):
    """HTML-only and JSON-only ablations are for offline research, never the CLI."""
    integer(count, 100)
    check(source in ("merge", "html", "jsonld"))
    check(type(text) is str and 0 < len(text.encode("utf8")) <= MAX_BYTES, "size")
    parser = Catalog()
    parser.feed(text)
    parser.close()
    check(not parser.stack, "nesting")
    body = index(map(visible, parser.articles), count) if source != "jsonld" else {}
    linked = {}
    if source == "jsonld" or (source == "merge" and parser.scripts):
        linked = index(map(machine, parser.scripts), count)
    if body and linked:
        check(body.keys() == linked.keys(), "sku-mismatch")
    rows, history = [], {}
    for sku in sorted(body or linked):
        unit, end, _ = (body or linked)[sku]
        a = body[sku][2] if body else None
        b = linked[sku][2] if linked else None
        if body and linked:
            check(body[sku][:2] == linked[sku][:2], "offer-mismatch")
            check(a is None or b is None or a == b, "history-mismatch")
        pair = a or b or (None, None)
        rows.append([sku, unit, end, *pair])
        history[sku] = ("missing", "html", "jsonld", "both")[
            int(bool(a)) + 2 * int(bool(b))
        ]
    return {"rows": rows, "history": history}


def read(text, count=8):
    """Return rows [sku, unit, end_ms, observed_ms, regular] and provenance per SKU."""
    try:
        return _read(text, count)
    except (RecursionError, AssertionError, json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError("syntax") from exc


def candidates(rows, since, at):
    """Only candidates for fresh checks. Missing history never proves a renewal."""
    integer(since, MAX_TIME)
    integer(at, MAX_TIME)
    check(since < at, "window")
    result = []
    for sku, unit, end, stamp, regular in rows:
        if stamp is None:
            continue
        check(stamp <= at, "future")
        if since < stamp and at < end and unit < regular:
            result.append((unit, sku))
    return [sku for _, sku in sorted(result)]


def main(argv=None):
    cli = argparse.ArgumentParser(
        description="저장한 오퍼워치 실습 카드만 읽습니다. 가격·기한과 이력 사본을 대조합니다."
    )
    cli.add_argument("--count", type=int, default=8, help="예상 상품 수 1~100 (기본 8)")
    cli.add_argument("--since-ms", type=int, help="관심 등록 시각 (UTC 밀리초)")
    cli.add_argument("--at-ms", type=int, help="카드 조회 시각 (UTC 밀리초)")
    opts = cli.parse_args(argv)
    try:
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        check(len(raw) <= MAX_BYTES, "size")
        result = read(raw.decode("utf8"), opts.count)
        if opts.since_ms is not None or opts.at_ms is not None:
            check(None not in (opts.since_ms, opts.at_ms), "window")
            result["recheck"] = candidates(result["rows"], opts.since_ms, opts.at_ms)
    except (ValueError, OSError) as exc:
        reason = str(exc)
        if not re.fullmatch("[a-z-]{1,32}", reason):
            reason = "format"
        print(json.dumps({"hold": reason}, separators=(",", ":")), file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
