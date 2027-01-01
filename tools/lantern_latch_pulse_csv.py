"""Read one complete, dated KRW seller export. Identity stays on the seller side."""

import json
import re
from datetime import datetime

LIMIT = 4 * 1024 * 1024
MAX_ROWS = 2000
IDENTITY = [
    "link",
    "gtin",
    "mpn",
    "brand",
    "item_group_id",
    "feed_label",
    "content_language",
    "size",
    "color",
    "condition",
    "target_country",
    "channel",
    "material",
    "pattern",
    "gender",
    "age_group",
    "identifier_exists",
    "mobile_link",
]
REQUIRED = {"id", "price", "availability", "observed_at"}
SHIPPING = {"shipping": "KR:::", "shipping(country:price)": "KR:"}
KNOWN = (
    REQUIRED
    | set(IDENTITY)
    | set(SHIPPING)
    | {
        "sale_price",
        "sale_price_effective_date",
        "title",
        "description",
        "image_link",
        "google_product_category",
        "product_type",
        "additional_image_link",
        "custom_label_0",
        "custom_label_1",
        "custom_label_2",
        "custom_label_3",
        "custom_label_4",
    }
)


def need(ok):
    if not ok:
        raise ValueError("Hold this seller export")


def records(text):
    """Reject stray quotes even in ignored columns. Two adjacent quotes escape one."""
    delim = "\t" if "\t" in text.partition("\n")[0].partition("\r")[0] else ","
    unquoted = re.compile(f'[^"\\r\\n{delim}]*')
    pos = 0
    while pos < len(text):
        cells = []
        while True:
            need(len(cells) < 512)
            if text.startswith('"', pos):
                pos += 1
                start = pos
                while True:
                    end = text.find('"', pos)
                    need(end >= 0)
                    pos = end + 1
                    if not text.startswith('"', pos):
                        break
                    pos += 1
                cells.append(text[start:end].replace('""', '"'))
            else:
                match = unquoted.match(text, pos)
                cells.append(match[0])
                pos = match.end()
            if not text.startswith(delim, pos):
                break
            pos += 1
        if pos < len(text):
            need(text[pos] in "\r\n")
            pos += 2 if text.startswith("\r\n", pos) else 1
        yield cells


def timestamp(text):
    # Match Launch.time's whole-second precision. Require an explicit offset.
    m = re.fullmatch(
        r"(20\d\d-\d\d-\d\dT\d\d:[0-5]\d(?::[0-5]\d(?:\.0{1,9})?)?)"
        r"(Z|[+-]\d\d:?\d\d)",
        text,
        re.ASCII,
    )
    # Some Python versions normalize 24:00 to the next day.
    need(m and int(m[1][11:13]) < 24)
    zone = m[2].replace(":", "")
    if zone != "Z":
        need(zone != "-0000" and int(zone[3:]) < 60 and int(zone[1:]) <= 1400)
    return int(datetime.fromisoformat(text).timestamp()) * 1000


def amount(text):
    m = re.fullmatch(r"(0|[1-9][0-9]{0,11})(?:\.0{1,2})? KRW", text)
    need(m)
    return int(m[1])


def item(row, shipping, at):
    need(re.fullmatch("in[ _]stock", row["availability"], re.ASCII | re.IGNORECASE))
    need(not any(value for name, value in row.items() if name not in KNOWN))
    need(row.get("target_country", "") in ("", "KR"))
    need(row.get("channel", "").lower() in ("", "online"))
    prefix = SHIPPING[shipping]
    need(row[shipping].startswith(prefix))
    fee = amount(row[shipping][len(prefix) :])
    price = amount(row["price"])
    need(price > 0)
    period = row.get("sale_price_effective_date")
    if row.get("sale_price"):
        sale = amount(row["sale_price"])
        need(0 < sale < price)
        if period:
            need(period.count("/") == 1)
            start, end = map(timestamp, period.split("/"))
            need(start < end and at != end)
            if start <= at < end:
                price = sale
        else:
            price = sale
    else:
        need(not period)
    need(price + fee < 10**12)
    identity = [row.get(key, "") for key in IDENTITY]
    need(all(v == v.strip() and v.isprintable() for v in identity))
    return [price, fee, json.dumps(identity, ensure_ascii=False, separators=(",", ":"))]


def read(raw: bytes) -> dict:
    """Reject the entire snapshot if any product cannot be priced unambiguously."""
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8-sig")
    need(not re.search(r"[\x00\ufffd\ufeff]", text))
    rows = records(text)
    names = next(rows, [])
    need(all(re.fullmatch(r"[a-z][a-z0-9_]*(?:\([a-z_:]+\))?", k) for k in names))
    need(len(names) == len(set(names)) and REQUIRED.issubset(names))
    shipping = [k for k in names if k == "shipping" or k.startswith("shipping(")]
    need(len(shipping) == 1 and shipping[0] in SHIPPING)
    at = None
    items = {}
    seen = set()
    for cells in rows:
        need(len(items) < MAX_ROWS and len(cells) == len(names))
        row = dict(zip(names, cells, strict=True))
        sku = row["id"]
        need(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,49}", sku))
        need(sku.lower() not in seen)
        seen.add(sku.lower())
        observed = timestamp(row["observed_at"])
        need(at is None or observed == at)
        at = observed
        items[sku] = item(row, shipping[0], at)
    need(items)
    return {"at": at, "items": items}
