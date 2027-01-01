"""Offline reader for one preselected KRW product. Never sends a request."""

import json
import re
import sys

SCOPE = "KR-63122-1-KRW"
KEY = "offerwatch-detour"
LIMIT = 65536
TITLE = '<table data-offerwatch="1"><caption>'
HEAD = "</caption><thead><tr><th>구분</th><th>저장 ms</th><th>종료 ms</th><th>상품가</th><th>배송비</th><th>총액</th></tr></thead><tbody>"
FOOT = "</tbody></table>"


def need(ok):
    if not ok:
        raise ValueError("Unverified product history")


def unique(pairs):
    value = dict(pairs)
    need(len(value) == len(pairs))
    return value


def reject(_):
    raise ValueError("Invalid number")


def validate(sku, rows, now):
    need(type(sku) is str and re.fullmatch(r"[A-Z0-9][A-Z0-9_.-]{0,49}", sku))
    need(type(now) is int and 0 < now < 10**13)
    need(type(rows) is list and 1 <= len(rows) <= 2)
    before = 0
    for row in rows:
        need(type(row) is list and len(row) == 4 and all(type(n) is int for n in row))
        at, end, unit, fee = row
        need(before < at // 1000 and at <= now and at < end < 10**13)
        need(unit > 0 and fee >= 0 and unit + fee < 10**12)
        before = at // 1000
    need(rows[-1][1] > now)
    return rows


def table(sku, rows):
    result = TITLE + sku + " · " + SCOPE + HEAD
    for index, (at, end, unit, fee) in enumerate(rows):
        label = "현재" if index + 1 == len(rows) else "직전"
        result += (
            "<tr><th>"
            + label
            + "</th>"
            + "".join(f"<td>{n}</td>" for n in (at, end, unit, fee, unit + fee))
            + "</tr>"
        )
    return result + FOOT


def decode(raw, mode, sku, now):
    """Consume only the specified block. No URL, callback or markup execution."""
    need(
        type(raw) is bytes and 0 < len(raw) <= LIMIT and mode in ("api", "html", "feed")
    )
    text = raw.decode("utf-8")
    if mode == "html":
        intro, marker, rest = text.partition(TITLE)
        need(marker and "<table" not in intro and text.count(TITLE) == 1)
        numbers = re.findall(r"<td>([0-9]{1,13})</td>", rest)
        need(len(numbers) in (5, 10))
        rows = [list(map(int, numbers[i : i + 4])) for i in range(0, len(numbers), 5)]
        validate(sku, rows, now)
        need(marker + rest == table(sku, rows))
        if intro:
            unit = f"{rows[-1][2]:,}"
            price = re.findall(
                r'<ins aria-hidden="true"><span class="woocommerce-Price-amount amount"><bdi>([0-9,]+)<span',
                intro,
            )
            need(price == [unit] and intro.count("<ins") == 1)
            need(intro.endswith(f"Current price is: {unit}&#8361;.</span>"))
        return rows
    doc = json.loads(text, object_pairs_hook=unique, parse_constant=reject)
    need(type(doc) is dict)
    if mode == "api":
        need(
            doc["sku"] == sku
            and doc["is_in_stock"] is True
            and doc["is_purchasable"] is True
        )
        prices = doc["prices"]
        need(
            prices["currency_code"] == "KRW"
            and type(prices["currency_minor_unit"]) is int
            and prices["currency_minor_unit"] == 0
        )
        block = doc["extensions"][KEY]
    else:
        block = doc
    need(type(block) is dict and set(block) == {"v", "scope", "sku", "rows"})
    need(
        type(block["v"]) is int
        and block["v"] == 1
        and block["sku"] == sku
        and block["scope"] == SCOPE
    )
    rows = validate(sku, block["rows"], now)
    if mode == "api":
        need(prices["price"] == str(rows[-1][2]))
    return rows


def merge(prior, received):
    """Reject an older head, rewritten overlap, or retroactive insertion."""
    need(prior and received and received[-1][0] >= prior[-1][0])
    known = {r[0] // 1000: r for r in prior}
    stop = prior[-1][0] // 1000
    for row in received:
        second = row[0] // 1000
        if second <= stop:
            need(known.get(second) == row)
    return prior + [row for row in received if row[0] // 1000 > stop]


def compare(sku, cap, now, earlier, raw, mode):
    """Educational comparison. An observed crossing still requires a fresh cart."""
    need(type(cap) is int and 0 < cap < 10**12)
    validate(sku, [earlier], earlier[0])
    received = decode(raw, mode, sku, now)
    rows = merge([earlier], received)
    totals = [row[2] + row[3] for row in rows]
    crossed = len(totals) > 1 and totals[-2] > cap >= totals[-1]
    current = earlier[2] + earlier[3] > cap >= totals[-1]
    return {
        "totals": totals,
        "current_only": current,
        "with_history": crossed,
        "newer": rows[-1][0] > earlier[0],
        "shown": False,
        "ordered": False,
    }


def main():
    try:
        need(len(sys.argv) == 2)
        body = sys.stdin.buffer.read(LIMIT + 1)
        need(len(body) <= LIMIT)
        obj = json.loads(body.decode(), object_pairs_hook=unique, parse_constant=reject)
        need(
            type(obj) is dict
            and set(obj) == {"sku", "cap", "now", "earlier", "product"}
        )
        mode = sys.argv[1]
        product = obj.pop("product")
        raw = (
            product.encode()
            if mode == "html"
            else json.dumps(product, allow_nan=False).encode()
        )
        print(json.dumps(compare(**obj, raw=raw, mode=mode), ensure_ascii=True))
    except (
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        ValueError,
        OSError,
        OverflowError,
        RecursionError,
    ):
        print('{"status":"hold","shown":false,"ordered":false}')
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
