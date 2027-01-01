"""Frozen controls for unfamiliar single-sentence public sale notices."""

import re
from collections import Counter

from tools import sale_card as card
from tools import sale_pair as pair
from tools.sale_times import require

DATES = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
PRICE = re.compile("[1-9][0-9]{0,11}")
LABEL = re.compile("[a-z0-9][a-z0-9-]{0,39}")
SKU = "LT-83"
GROUPS = {"mixed": "wave-45", "word": "summertime", "numeric": "84027", "tie": "105000"}


def values(group, phase):
    offer = {
        "sku": SKU,
        "identifier": GROUPS[group],
        "priceCurrency": "KRW",
        "price": "95000",
        "validFrom": "2027-03-01T09:00:00Z",
        "validThrough": "2027-03-02T12:00:00Z",
    }
    changes = {
        "start": {"price": "105000", "validThrough": "2027-03-02T11:00:10Z"},
        "cut": {},
        "new": {
            "identifier": "82426",
            "price": "89500",
            "validFrom": "2027-03-02T10:55:00Z",
        },
        "costly": {"price": "100001"},
        "late": {"validThrough": "2027-03-02T11:00:59Z"},
        "other": {"sku": "LT-84"},
    }
    return dict(offer, **changes[phase])


def eligible(row):
    return (
        row["sku"] == SKU
        and int(row["price"]) <= 100000
        and row["validFrom"] <= "2027-03-02T11:00:00Z"
        and row["validThrough"] >= "2027-03-02T11:01:00Z"
    )


def attempt(fn, *args):
    try:
        return fn(*args)
    except ValueError:
        return None


def shape(text, sku):
    """The watch already knows the SKU. Recover dates by chronology and currency by code."""
    text = pair.line(text)
    times = sorted(DATES.findall(text))
    require(len(times) == 2 and text.count(sku) == text.count("KRW") == 1)
    rest = DATES.sub(" ", text).replace(sku, " ")
    # Keep hyphens within a label. Ignore non-numeric words except where raw
    # inline elements already distinguish the six literal field values.
    words = re.findall(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*", rest.replace("KRW", " "))
    tokens = [v for v in words if any(c.isdigit() for c in v)]
    require(len(tokens) == 2)
    return solve(tokens, sku, times, text)


def solve(tokens, sku, times, text):
    choices = set()
    for price, label in (tokens, tokens[::-1]):
        if PRICE.fullmatch(price) and LABEL.fullmatch(label):
            choices.add((price, label))
    if len(choices) > 1:
        # Admit a numeric label when only one number is immediately next to KRW.
        choices = {
            (p, l)
            for p, l in choices
            if re.search(r"(?<![0-9])" + p + r"\s*KRW|KRW\s*" + p + r"(?![0-9])", text)
        }
    require(len(choices) == 1)
    price, label = choices.pop()
    return pair.public(
        {
            "sku": sku,
            "identifier": label,
            "price": price,
            "priceCurrency": "KRW",
            "validFrom": times[0],
            "validThrough": times[1],
        }
    )


def plain_example(raw, sku):
    """Stronger initial control uses all six span/time boundaries, no role labels."""
    parsed = pair.unpack(raw)
    entries = [t for _, _, t in parsed.items]
    times = sorted(v for v in entries if DATES.fullmatch(v))
    require(len(times) == 2 and entries.count(sku) == entries.count("KRW") == 1)
    rest = [v for v in entries if v not in times and v not in ("KRW", sku)]
    require(len(rest) == 2)
    full = parsed.gaps[0] + "".join(
        t + s for t, s in zip(entries, parsed.gaps[1:], strict=True)
    )
    fields = solve(rest, sku, times, full)
    order = [next(k for k, v in fields.items() if v == token) for token in entries]
    require(max(Counter(entries).values()) == 1)
    return pair.checked(fields, order, parsed.gaps)


def bootstrap(raw, sku):
    if "itemprop=" in raw or "data-ow-field=" in raw:
        pattern, first = pair.marked(raw)
        require(first["sku"] == sku)
        return pattern
    return plain_example(raw, sku)


def readers(plain, labeled, verified, initial, text):
    result = {"four": attempt(card.from_text, text), "shape": attempt(shape, text, SKU)}
    for key, engine in (
        ("plain", attempt(bootstrap, plain, SKU)),
        ("with_price", attempt(with_price, plain, SKU, verified["price"])),
        ("marked", attempt(bootstrap, labeled, SKU)),
        ("reviewed", attempt(pair.fit, verified, initial)),
    ):
        result[key] = attempt(engine.read, text) if engine else None
    return result


def with_price(raw, sku, price):
    """Extra strong control. User supplies the original confirmed price too."""
    parsed = pair.unpack(raw)
    entries = [v for _, _, v in parsed.items]
    times = sorted(v for v in entries if DATES.fullmatch(v))
    require(len(times) == 2 and entries.count(sku) == entries.count("KRW") == 1)
    prices = [i for i, v in enumerate(entries) if v == price]
    if len(prices) > 1:
        currency = entries.index("KRW")
        # Price and code can coincide. Disambiguate by KRW adjacency or explicit
        # labels in four languages, while keeping the field spans unchanged.
        near = [i for i in prices if abs(i - currency) == 1]
        if len(near) == 1:
            prices = near
        else:
            prices = [
                i
                for i in prices
                if re.search(
                    r"(?:가격|가|금액|price|now|sale price|amount|価格|円)[^a-zA-Z0-9]{0,5}$",
                    parsed.gaps[i],
                    re.IGNORECASE,
                )
            ]
    require(len(prices) == 1)
    roles = {
        sku: "sku",
        "KRW": "priceCurrency",
        times[0]: "validFrom",
        times[1]: "validThrough",
    }
    order = [
        "price" if i == prices[0] else roles.get(v, "identifier")
        for i, v in enumerate(entries)
    ]
    return pair.checked(dict(zip(order, entries, strict=True)), order, parsed.gaps)
