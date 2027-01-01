"""One-offer research reader for a closed, canonical seller HTML profile."""

import json
import re
from datetime import datetime, timezone

MODES = ("plain", "linked", "visible", "marked")
AGENTS = (*MODES, "visit")
NAMES = [f"WX-{i}" for i in range(101, 117)]
HEADER = '<!doctype html><meta charset="utf-8"><title>Offers</title>'
PAT = re.compile(
    r'<article><h2>(WX-1\d\d)</h2><p>(\d{1,10}) KRW</p><time datetime="([^"]{20})">\3</time>(?:<p>Regular (\d{1,13}) (\d{1,10}) KRW</p>)?</article>(?:<script type="application/ld\+json">(.+)</script>)?',
    re.ASCII,
)


def require(ok):
    if not ok:
        raise ValueError("hold")


def valid(x, limit=4102444800000):
    return type(x) is int and 0 < x <= limit


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False)


def iso(end):
    require(valid(end) and end % 1000 == 0)
    return datetime.fromtimestamp(end // 1000, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def document(rows, mode):
    require(mode in MODES and len(rows) == 16)
    output = [HEADER]
    for key, (sku, unit, end, stamp, prior) in zip(NAMES, rows, strict=True):
        require(key == sku and valid(unit, 9999999999))
        when = iso(end)
        card = f'<article><h2>{sku}</h2><p>{unit} KRW</p><time datetime="{when}">{when}</time>'
        if mode in ("marked", "visible"):
            require(type(stamp) is int and type(prior) is int)
            require(
                (stamp == prior == 0)
                or (valid(stamp) and stamp < end and valid(prior, 9999999999))
            )
        if mode == "visible":
            card += f"<p>Regular {stamp} {prior} KRW</p>"
        card += "</article>"
        if mode in ("linked", "marked"):
            value = {
                "@context": "https://schema.org",
                "@type": "Product",
                "sku": sku,
                "offers": {
                    "@type": "Offer",
                    "price": unit,
                    "priceCurrency": "KRW",
                    "validThrough": when,
                },
            }
            if mode == "marked":
                value["additionalProperty"] = [
                    {"@type": "PropertyValue", "name": n, "value": v}
                    for n, v in (("regularObservedMs", stamp), ("regularKRW", prior))
                ]
            card += '<script type="application/ld+json">' + encode(value) + "</script>"
        output.append(card)
    return "\n".join(output)


def parse(body, at):
    """No markup execution, network expansion, language guessing or tolerant fallback."""
    require(valid(at) and type(body) is str and body.isascii() and len(body) <= 16384)
    lines = body.split("\n")
    require(len(lines) == 17 and lines[0] == HEADER)
    records = []
    styles = set()
    for line in lines[1:]:
        match = PAT.fullmatch(line)
        require(match)
        sku, price, expiry, a, b, extra = match.groups()
        end = (
            int(
                datetime.strptime(expiry, "%Y-%m-%dT%H:%M:%SZ")
                .replace(tzinfo=timezone.utc)
                .timestamp()
            )
            * 1000
        )
        if extra:
            info = json.loads(extra)
            require(type(info) is dict)
            if "additionalProperty" in info:
                parts = info["additionalProperty"]
                require(
                    type(parts) is list
                    and len(parts) == 2
                    and all(type(v) is dict for v in parts)
                )
                a, b = (p.get("value") for p in parts)
                styles.add("marked")
            else:
                styles.add("linked")
        elif a is not None:
            a, b = int(a), int(b)
            styles.add("visible")
        else:
            styles.add("plain")
        require(a is None or (type(a) is int and 0 <= a <= at))
        records.append([sku, int(price), end, a, b])
    require(len(styles) == 1 and document(records, styles.pop()) == body)
    return records


def choose(rows, since, at, consent, middle=None, strict=False):
    require(valid(since) and valid(at) and since < at and type(consent) is bool)
    require(len(rows) == len(NAMES))
    if not consent:
        return []
    if middle is not None:
        require(type(middle) is list and len(middle) == 16)
    options = []
    for i, (sku, unit, end, stamp, prior) in enumerate(rows):
        require(sku == NAMES[i] and valid(unit, 9999999999) and valid(end))
        if end - at < 1400 or unit > 100000:
            continue
        if middle is not None:
            require(valid(middle[i], 9999999999))
            if middle[i] <= unit:
                continue
        elif stamp is None:
            if strict:
                continue
        elif not (since < stamp <= at and unit < prior):
            continue
        options.append((unit, sku))
    return [min(options)[1]] if options else []
