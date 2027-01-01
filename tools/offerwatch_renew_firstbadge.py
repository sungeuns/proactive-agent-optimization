"""Small offline formatter for one public product. No account, buyer limits or network."""

import json
import re
import sys
from html.parser import HTMLParser


def need(ok):
    if not ok:
        raise ValueError("Invalid or incomplete public price record")


def positive(n):
    return type(n) is int and 1 <= n <= 999999999


def record(store, sku, first, prices):
    need(
        all(
            type(x) is str and re.fullmatch(r"[A-Za-z0-9_-]{1,48}", x)
            for x in (store, sku)
        )
    )
    need(
        type(prices) is list
        and 1 <= len(prices) <= 10
        and all(positive(n) for n in prices)
    )
    need(positive(first) and positive(first + len(prices) - 1))
    return {
        "store": store,
        "sku": sku,
        "currency": "KRW",
        "first": first,
        "last": first + len(prices) - 1,
        "prices": list(prices),
    }


def check(obj):
    need(
        type(obj) is dict
        and set(obj) == {"store", "sku", "currency", "first", "last", "prices"}
    )
    row = record(obj["store"], obj["sku"], obj["first"], obj["prices"])
    need(positive(obj["last"]) and row == obj)
    return row


def label(row):
    r = check(row)
    prices = " → ".join(f"{p:,}원" for p in r["prices"])
    return f"상품 {r['sku']} · 공개 가격 {r['first']}~{r['last']}회 (과거순) {prices}"


def badge(row):
    raw = json.dumps(check(row), separators=(",", ":"))
    return f"""<p class="ow-history" data-ow-history='{raw}'>{label(row)}</p>"""


def decode(raw):
    def unique(pairs):
        obj = dict(pairs)
        need(len(obj) == len(pairs))
        return obj

    return json.loads(raw, object_pairs_hook=unique)


class Reader(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.page = None
        self.text = []
        self.active = False

    def handle_starttag(self, tag, attrs):
        need(not self.active)
        d = dict(attrs)
        if "data-ow-history" in d or "ow-history" in (d.get("class") or "").split():
            need(tag == "p" and len(d) == len(attrs) and self.page is None)
            need(
                d.get("class") == "ow-history"
                and isinstance(d.get("data-ow-history"), str)
            )
            self.page = check(decode(d["data-ow-history"]))
            self.active = True

    def handle_data(self, data):
        if self.active:
            self.text.append(data)

    def handle_endtag(self, tag):
        if self.active:
            need(tag == "p")
            self.active = False


def read(text, store, sku, price):
    """Require one intact badge AND a matching authoritative current price."""
    parser = Reader()
    parser.feed(text)
    parser.close()
    r = parser.page
    need(r is not None and not parser.active and "".join(parser.text) == label(r))
    need(
        positive(price)
        and (r["store"], r["sku"], r["prices"][-1]) == (store, sku, price)
    )
    return r


def status(row, cursor, cap):
    r = check(row)
    need(positive(cursor) and positive(cap))
    if not r["first"] <= cursor <= r["last"]:
        return "unknown"
    prices = r["prices"][cursor - r["first"] :]
    return "check" if prices[-1] <= cap < max(prices) else "quiet"


def witnessed(row, cursor, cap):
    """A stored low price at both ends may still have an observable intervening high."""
    decision = status(row, cursor, cap)
    if (
        decision == "unknown"
        and cursor < row["first"]
        and row["prices"][-1] <= cap < max(row["prices"])
    ):
        return "check"
    return decision


if __name__ == "__main__":
    raw = sys.stdin.buffer.read(2_000_001)
    need(len(raw) <= 2_000_000)
    args = decode(raw.decode("utf8"))
    if sys.argv[1:] == ["make"]:
        print(badge(args))
    elif sys.argv[1:] == ["read"]:
        print(json.dumps(read(**args), separators=(",", ":")))
    else:
        raise SystemExit("Use Badge.py make or Badge.py read with local JSON")
