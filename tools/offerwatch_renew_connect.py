"""Read the bounded KRW subset of an existing seller file. No I/O or user preferences."""

import json
import re

if __package__:
    from . import lantern_latch_pulse_csv as source
else:
    import lantern_latch_pulse_csv as source

MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 50000
REQUIRED = {"id", "price", "availability"}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,49}")


def need(ok, reason="shape"):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs))
    return d


def bad(_):
    raise ValueError("json")


def instant(s):
    try:
        return source.timestamp(s) // 1000
    except (ValueError, OverflowError, TypeError, AttributeError, IndexError):
        raise ValueError("time") from None


def money(s):
    try:
        return source.amount(s)
    except (ValueError, TypeError):
        raise ValueError("price") from None


def validate(price, sale, period, stock, fee):
    need(0 < price < 10**12 and price + fee < 10**12, "price")
    need(stock in ("in_stock", "out_of_stock"), "stock")
    start = end = None
    if sale is not None:
        need(0 < sale < price, "price")
    if period is not None:
        need(sale is not None and len(period) == 2, "time")
        start, end = (instant(x.strip()) for x in period)
        need(start < end, "time")
    return price, sale, start, end, stock, fee


def tabular(row, shipping):
    need(not any(v for k, v in row.items() if k not in source.KNOWN), "extra")
    need(
        row.get("target_country", "") in ("", "KR")
        and row.get("channel", "").lower() in ("", "online"),
        "extra",
    )
    prefix = source.SHIPPING[shipping]
    need(row[shipping].startswith(prefix), "fee")
    try:
        fee = money(row[shipping][len(prefix) :])
    except ValueError:
        raise ValueError("fee") from None
    return validate(
        money(row["price"]),
        money(row["sale_price"]) if row.get("sale_price") else None,
        row["sale_price_effective_date"].split("/")
        if row.get("sale_price_effective_date")
        else None,
        row["availability"].lower().replace(" ", "_"),
        fee,
    )


def micros(x):
    need(
        type(x) is dict
        and set(x) == {"amountMicros", "currencyCode"}
        and x["currencyCode"] == "KRW",
        "price",
    )
    s = x["amountMicros"]
    need(
        type(s) is str
        and re.fullmatch(r"0|[1-9][0-9]{0,17}", s)
        and not int(s) % 1000000,
        "price",
    )
    return int(s) // 1000000


def google(row):
    need(
        set(row) == {"offerId", "feedLabel", "contentLanguage", "productAttributes"}
        and row["feedLabel"] == "KR",
        "extra",
    )
    a = row["productAttributes"]
    need(
        type(a) is dict
        and set(a)
        <= {
            "title",
            "link",
            "description",
            "productTypes",
            "availability",
            "price",
            "salePrice",
            "salePriceEffectiveDate",
            "shipping",
            "imageLink",
            "brand",
            "gtin",
            "mpn",
            "condition",
            "additionalImageLinks",
            "identifierExists",
        },
        "extra",
    )
    rates = a.get("shipping")
    need(
        type(rates) is list
        and len(rates) == 1
        and type(rates[0]) is dict
        and set(rates[0]) == {"country", "price"}
        and rates[0]["country"] == "KR",
        "fee",
    )
    date = a.get("salePriceEffectiveDate")
    period = None
    if "salePriceEffectiveDate" in a:
        need(type(date) is dict and set(date) == {"startTime", "endTime"}, "time")
        period = [date["startTime"], date["endTime"]]
    return validate(
        micros(a["price"]),
        micros(a["salePrice"]) if "salePrice" in a else None,
        period,
        a["availability"].lower(),
        micros(rates[0]["price"]),
    )


def rows(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "size")
    text = raw.decode("utf-8-sig")
    need("\x00" not in text)
    if text.lstrip().startswith("["):
        data = json.loads(text, object_pairs_hook=unique, parse_constant=bad)
        need(type(data) is list and 0 < len(data) <= MAX_ROWS)
        for row in data:
            need(type(row) is dict)
            yield row.get("offerId"), row, None
    else:
        it = source.records(text)
        names = [s.lower().strip() for s in next(it, [])]
        need(
            all(names) and len(names) == len(set(names)) and REQUIRED <= set(names),
            "columns",
        )
        shipping = [
            n
            for n in names
            if n.startswith("shipping")
            and n not in ("shipping_label", "shipping_weight")
        ]
        need(len(shipping) == 1 and shipping[0] in source.SHIPPING, "fee")
        for i, cells in enumerate(it):
            need(i < MAX_ROWS and len(cells) == len(names), "columns")
            row = dict(zip(names, cells, strict=True))
            yield row["id"], row, shipping[0]


def inspect(raw):
    """Return valid products and 1-based data row diagnostics. Drop *all* copies of a repeated ID."""
    products = {}
    errors = {}
    seen = {}
    for pos, (key, row, shipping) in enumerate(rows(raw), 1):
        if type(key) is not str or not ID.fullmatch(key):
            errors[pos] = "id"
            continue
        alias = key.lower()
        if alias in seen:
            old, name = seen[alias]
            products.pop(name, None)
            errors[old] = errors[pos] = "duplicate"
            continue
        seen[alias] = pos, key
        try:
            products[key] = tabular(row, shipping) if shipping else google(row)
        except (AttributeError, KeyError, TypeError, IndexError):
            errors[pos] = "shape"
        except ValueError as e:
            errors[pos] = str(e)
    need(products or errors, "empty")
    return products, errors


def feed(raw):
    products, errors = inspect(raw)
    need(not errors, "invalid_rows")
    return products
