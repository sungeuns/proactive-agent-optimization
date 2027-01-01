"""Offline research tool. Build a public price snapshot or shortlist private cart checks."""

import argparse
import hashlib
import json
import re
import time
from pathlib import Path

from .woo_watch import Invalid, classify_price, load, positive, public_price, watches

FORMAT = "ow-lab/1"
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
MARKET = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
LIMIT = 10000


def valid_market(value):
    return isinstance(value, str) and MARKET.fullmatch(value) is not None


def unpack(document):
    if (
        type(document) is not dict
        or set(document)
        != {"format", "currency", "market", "observed", "until", "items"}
        or document["format"] != FORMAT
        or document["currency"] != "KRW"
        or not valid_market(document["market"])
        or not positive(document["observed"])
        or not positive(document["until"])
        or document["observed"] >= document["until"]
        or type(document["items"]) is not list
        or not 1 <= len(document["items"]) <= LIMIT
    ):
        raise Invalid("invalid public snapshot")
    by_id = {}
    names = set()
    for row in document["items"]:
        if type(row) is not list or len(row) != 4:
            raise Invalid("incomplete item")
        key, sku, price, state = row
        if (
            not positive(key)
            or key in by_id
            or type(sku) is not str
            or not SKU.fullmatch(sku)
            or sku.casefold() in names
            or not positive(price)
            or price >= 10**12
            or type(state) is not int
            or state not in (0, 1)
        ):
            raise Invalid("invalid or duplicated public item")
        by_id[key] = (sku, price, bool(state))
        names.add(sku.casefold())
    return by_id


def build(pages, market, observed, until):
    """Use the oldest source observation and earliest refresh deadline across these pages."""
    items = []
    for page in pages:
        if type(page) is not list or not 1 <= len(page) <= 100:
            raise Invalid(
                "expected a nonempty public Store API page of up to 100 items"
            )
        for row in page:
            if (
                type(row) is not dict
                or not positive(row.get("id"))
                or len(items) >= LIMIT
            ):
                raise Invalid("invalid or excessive public items")
            sku = row.get("sku")
            quote = public_price(row, sku)
            if quote is None:
                raise Invalid("unsupported product or price")
            price, available = quote
            items.append([row["id"], sku, price, int(available)])
    document = {
        "format": FORMAT,
        "currency": "KRW",
        "market": market,
        "observed": observed,
        "until": until,
        "items": items,
    }
    unpack(document)
    items.sort(key=lambda r: r[0])
    return document


def identifier(document):
    """Detect accidentally mixed exports. This public checksum does not authenticate a publisher."""
    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def split(document, size):
    """All parts of one bounded public snapshot must arrive together."""
    unpack(document)
    if not positive(size) or size > LIMIT:
        raise Invalid("unsupported page size")
    total = (len(document["items"]) + size - 1) // size
    key = identifier(document)
    return [
        document
        | {
            "items": document["items"][i : i + size],
            "part": [i // size + 1, total, key],
        }
        for i in range(0, len(document["items"]), size)
    ]


def combine(documents):
    """Accept one complete document or a complete, consistent set of numbered pages."""
    parts = {}
    header = None
    count = 0
    for page in documents:
        if type(page) is not dict:
            raise Invalid("invalid snapshot page")
        doc = {k: v for k, v in page.items() if k != "part"}
        unpack(doc)
        if "part" in page:
            info = page["part"]
            if (
                type(info) is not list
                or len(info) != 3
                or not positive(info[0])
                or not positive(info[1])
                or not info[0] <= info[1] <= LIMIT
                or type(info[2]) is not str
                or not re.fullmatch("[a-f0-9]{64}", info[2])
            ):
                raise Invalid("invalid snapshot page header")
            number, total, key = info
        else:
            number, total, key = 1, 1, None
        metadata = {k: v for k, v in doc.items() if k != "items"}
        prefix = (metadata, total, key)
        if number in parts or header is not None and prefix != header:
            raise Invalid("inconsistent or repeated snapshot pages")
        header = prefix
        parts[number] = doc["items"]
        count += len(doc["items"])
        if count > LIMIT:
            raise Invalid("too many products")
    if header is None or len(parts) != header[1]:
        raise Invalid("incomplete snapshot")
    metadata, _, key = header
    joined = metadata | {"items": [r for i in sorted(parts) for r in parts[i]]}
    unpack(joined)
    if key is not None and key != identifier(joined):
        raise Invalid("inconsistent snapshot content")
    return joined


def batches(paths):
    for path in paths:
        value = load(path)
        if type(value) is list:
            if not value:
                raise Invalid("empty snapshot bundle")
            yield from value
        else:
            yield value


def review(document, rows, market, now, max_age):
    """Return only prompt candidates for an independent, fresh, authorized cart check."""
    if not valid_market(market) or not positive(now) or not positive(max_age):
        raise Invalid("invalid local market or clock")
    wanted = watches(rows)
    by_id = unpack(document)
    if market != document["market"]:
        raise Invalid("different market")
    if (
        not document["observed"]
        <= now
        < min(document["until"], document["observed"] + max_age)
    ):
        raise Invalid("snapshot expired or clock inconsistent")
    output = {k: [] for k in ("confirm_cart", "unknown", "above", "unavailable")}
    for key, watch in sorted(wanted.items()):
        item = by_id.get(key)
        quote = item[1:] if item and item[0] == watch["sku"] else None
        output[classify_price(watch, quote)].append(key)
    return output


def encode(document):
    return json.dumps(document, separators=(",", ":"), ensure_ascii=True)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid inputs. See python3 -m tools.woo_list --help.\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    seller = commands.add_parser(
        "build", help="pack local public simple KRW product pages", allow_abbrev=False
    )
    seller.add_argument("pages", type=Path, nargs="+")
    seller.add_argument(
        "--observed",
        type=int,
        required=True,
        help="oldest source observation, Unix seconds",
    )
    seller.add_argument(
        "--until",
        type=int,
        required=True,
        help="earliest exclusive refresh deadline, Unix seconds",
    )
    seller.add_argument(
        "--page-size",
        type=int,
        help="return a bundle of numbered pages of this size",
    )
    reader = commands.add_parser(
        "review",
        help="select private cart checks, never send notifications",
        allow_abbrev=False,
    )
    reader.add_argument("watches", type=Path)
    reader.add_argument("snapshot", type=Path, nargs="+")
    reader.add_argument(
        "--max-age", type=int, required=True, help="exclusive maximum age in seconds"
    )
    reader.add_argument(
        "--at", type=int, help="replay clock in Unix seconds, defaults to current time"
    )
    for command in (seller, reader):
        command.add_argument(
            "--market",
            required=True,
            help="public label for one store and delivery market",
        )
    args = parser.parse_args()
    try:
        if args.command == "build":
            data = build(
                (load(p) for p in args.pages), args.market, args.observed, args.until
            )
            if args.page_size is not None:
                data = split(data, args.page_size)
        else:
            snapshot, rows = combine(batches(args.snapshot)), load(args.watches)
            now = int(time.time()) if args.at is None else args.at
            data = review(snapshot, rows, args.market, now, args.max_age)
        print(encode(data))
    except Invalid as exc:
        parser.exit(2, "Rejected (" + str(exc) + ").\n")


if __name__ == "__main__":
    main()
