"""One public product at a time. Local evidence, no authentication or delivery."""

import itertools
import json
import re
import sys

SKU = "SKU0000"
SCOPE = "KR-63122-1-KRW"
WINDOW, RESERVE, VISIBLE = 5000, 3630, 3500
MODES = ("seen", "clock", "pair", "peak", "full", "bands")
LIMIT = 65536
MAX = 10**13


def need(ok):
    if not ok:
        raise ValueError("Invalid price evidence")


def number(n, *, zero=False):
    need(type(n) is int and (0 if zero else 1) <= n < MAX)


def unique(pairs):
    data = dict(pairs)
    need(len(data) == len(pairs))
    return data


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()


def price_html(unit):
    def amount(value):
        return (
            f'<span class="woocommerce-Price-amount amount"><bdi>{value:,}'
            '<span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">'
            "&#8361;</span></bdi></span>"
        )

    return (
        f'<del aria-hidden="true">{amount(120000)}</del> '
        '<span class="screen-reader-text">Original price was: 120,000&#8361;.</span>'
        f'<ins aria-hidden="true">{amount(unit)}</ins>'
        f'<span class="screen-reader-text">Current price is: {unit:,}&#8361;.</span>'
    )


def parse_rows(rows, posted, allow_same=False):
    need(type(rows) is list and len(rows) <= 512)
    prior, amount = 0, None
    for pair in rows:
        need(type(pair) is list and len(pair) == 2)
        at, value = pair
        number(at)
        number(value)
        need(prior < at <= posted and (allow_same or value != amount))
        prior, amount = at, value


def publish(samples, unit, fee, end, posted, mode):
    """Input covers the entire agreed window. Missing intervals invalidate it upstream."""
    number(posted)
    number(unit)
    number(fee, zero=True)
    need(mode in MODES)
    need(type(samples) is list and samples)
    parse_rows(samples, posted, True)
    changes = []
    for row in samples:
        if not changes or row[1] != changes[-1][1]:
            changes.append(row)
    total = unit + fee
    need(total == changes[-1][1])
    if mode == "bands":
        high = total
        rows = []
        for next_row, prior in itertools.pairwise(reversed(changes)):
            if posted - next_row[0] >= WINDOW - RESERVE:
                break
            if prior[1] > high:
                rows.append([next_row[0], prior[1]])
                high = prior[1]
        rows.reverse()
    elif mode == "peak":
        # Only a lower bound on the crossing time. The latest exit wins ties.
        candidates = [
            (a[1], b[0])
            for a, b in itertools.pairwise(changes)
            if posted - b[0] < WINDOW - RESERVE and a[1] > total
        ]
        rows = [list(reversed(max(candidates)))] if candidates else []
    else:
        rows = {
            "seen": [],
            "clock": changes[-1:],
            "pair": changes[-2:],
            "full": changes,
        }[mode]
    data = {
        "sku": SKU,
        "scope": SCOPE,
        "v": 1,
        "mode": mode,
        "unit": unit,
        "fee": fee,
        "end": end,
        "posted": posted,
        "rows": [list(x) for x in rows],
    }
    validate(data, mode, posted)
    return data


def validate(d, mode, now):
    number(now)
    need(
        type(d) is dict
        and set(d)
        == {"sku", "scope", "v", "mode", "unit", "fee", "end", "posted", "rows"}
    )
    need(
        d["sku"] == SKU and d["scope"] == SCOPE and type(d["v"]) is int and d["v"] == 1
    )
    need(mode in MODES and mode == d["mode"])
    for k in ("unit", "fee", "end", "posted"):
        number(d[k], zero=k == "fee")
    total = d["unit"] + d["fee"]
    number(total)
    need(d["posted"] <= now < d["end"])
    r = d["rows"]
    parse_rows(r, d["posted"])
    if mode == "seen":
        need(not r)
    elif mode in ("peak", "bands"):
        need(mode == "bands" or len(r) <= 1)
        amount = total
        for at, value in reversed(r):
            need(value > amount and d["posted"] - at < WINDOW - RESERVE)
            amount = value
    else:
        need(
            1 <= len(r) <= {"clock": 1, "pair": 2, "full": 512}[mode]
            and r[-1][1] == total
        )


def render(d, kind):
    if kind == "api":
        return encode(d)
    need(kind == "html")

    def cells(values):
        return "<tr>" + "".join(f"<td>{n}</td>" for n in values) + "</tr>"

    return (
        price_html(d["unit"])
        + "<table><caption>"
        + SKU
        + " · "
        + SCOPE
        + " · v1 · "
        + d["mode"]
        + "</caption><thead><tr><th>상품가</th><th>배송비</th><th>종료 ms</th><th>게시 ms</th></tr></thead><tbody>"
        + cells([d[k] for k in ("unit", "fee", "end", "posted")])
        + (
            "<tr><th>이탈 ms</th><th>직전 최고 총액</th></tr>"
            if d["mode"] in ("peak", "bands")
            else "<tr><th>적용 ms</th><th>총액</th></tr>"
        )
        + "".join(cells(row) for row in d["rows"])
        + "</tbody></table>"
    ).encode()


def decode(raw, kind, mode, now):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    text = raw.decode("utf-8")
    if kind == "api":
        d = json.loads(text, object_pairs_hook=unique)
    else:
        need(kind == "html")
        values = [int(n) for n in re.findall(r"<td>([0-9]{1,13})</td>", text)]
        need(len(values) >= 4 and len(values) % 2 == 0)
        d = {
            "sku": SKU,
            "scope": SCOPE,
            "v": 1,
            "mode": mode,
            "unit": values[0],
            "fee": values[1],
            "end": values[2],
            "posted": values[3],
            "rows": [values[i : i + 2] for i in range(4, len(values), 2)],
        }
    validate(d, mode, now)
    need(render(d, kind) == raw)
    return d


def review(first, last, cap, now):
    """Reopen a single consented watch. Never emits an alert."""
    number(cap)
    mode = first["mode"]
    validate(first, mode, first["posted"])
    validate(last, mode, now)
    start = first["posted"]
    need(start < last["posted"] and first["end"] == last["end"])
    current = last["unit"] + last["fee"]
    initial = first["unit"] + first["fee"]
    rows = last["rows"]
    entered = None
    if mode in ("peak", "bands"):
        for at, high in reversed(rows):
            if at > start and current <= cap < high:
                entered = at
                break
    else:
        if mode == "full":
            need(rows[: len(first["rows"])] == first["rows"])
            need([p for p in rows if p[0] <= start] == first["rows"])
        prior = initial
        entries = [[now, current]] if mode == "seen" else rows
        for stamp, price in entries:
            if stamp <= start:
                need([stamp, price] in first["rows"])
                continue
            if price > cap:
                entered = None
            elif prior > cap:
                entered = stamp
            prior = price
        need(prior == current)
    end = min(last["end"], entered + WINDOW) if entered is not None else None
    return {
        "from_ms": entered,
        "until_ms": end,
        "action": "check" if end is not None and now + RESERVE < end else "quiet",
    }


if __name__ == "__main__":
    try:
        body = sys.stdin.buffer.read(2 * LIMIT + 1)
        need(len(body) <= 2 * LIMIT)
        request = json.loads(body.decode(), object_pairs_hook=unique)
        need(type(request) is dict and set(request) == {"first", "last", "cap", "now"})
        print(encode(review(**request)).decode())
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise SystemExit("Invalid price evidence")
