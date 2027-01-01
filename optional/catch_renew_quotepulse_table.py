"""Check one frozen merchant's public quantity table against independent carts."""

import json
import re
from hashlib import sha256
from itertools import pairwise
from pathlib import Path

FILE = (
    Path(__file__).resolve().parents[1]
    / "results/measured/catch-renew-quotepulse-plugin.json"
)
PIN = "477098740f0732f415dc55b559d5da21d9dd5b8659083129e011e32f705d4a2d"
A, B = 96000, 97000
FOCUS = 280000
RULE = re.compile(
    r"Title Range Discount QuotePulse local ([12]) ([1-9][0-9]?)% &#8361;([1-9][0-9]?,[0-9]{3})"
)


def need(ok):
    if not ok:
        raise ValueError("Unverified quantity table fixture")


def price_markup(price):
    return (
        '<span class="woocommerce-Price-amount amount"><bdi>'
        '<span class="woocommerce-Price-currencySymbol" translate="no" dir="auto">'
        f"&#8361;</span>{price:,}</bdi></span>"
    )


def markup(single=A):
    first = price_markup(A)
    if single != A:
        first = f"<del>{first}</del>&nbsp;<ins>{price_markup(single)}</ins>"
    return [first, price_markup(B)]


def amount(surface, html, *, enabled, quantity=2, trust_empty=True):
    """Only the fixture's public hook text and base price markup. Fail closed."""
    if (
        enabled is not True
        or type(surface) is not str
        or type(quantity) is not int
        or quantity not in (1, 2)
    ):
        return None
    single = pair = A
    if surface == "":
        if trust_empty is not True:
            return None
    else:
        found = RULE.fullmatch(surface)
        if not found:
            return None
        n, percentage, price = found.groups()
        value = int(price.replace(",", ""))
        if value * 100 != A * (100 - int(percentage)):
            return None
        if n == "1":
            single = value
        else:
            pair = value
    if html != markup(single):
        return None
    return (single if quantity == 1 else 2 * pair) + B


def public(rows, enabled, quantity=2, trust_empty=True):
    return [
        amount(
            row["surface"],
            row["html"],
            enabled=enabled,
            quantity=quantity,
            trust_empty=trust_empty,
        )
        for row in rows
    ]


def single_html(row):
    # Last displayed A amount after any struck-out amount, without the table.
    prices = re.findall(r"&#8361;</span>([0-9,]+)</bdi>", row["html"][0])
    return 2 * int(prices[-1].replace(",", "")) + B


def ignore_quantity(row):
    match = RULE.fullmatch(row["surface"])
    unit = A if not match else int(match[3].replace(",", ""))
    return 2 * unit + B


def confirm_missing(rows):
    values = public(rows, True, trust_empty=False)
    return [
        row["carts"][0]["total"] if quote is None else quote
        for row, quote in zip(rows, values, strict=True)
    ], values.count(None)


def frozen():
    raw = FILE.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def cart_amount(cart, n, reverse):
    a, b = cart["lines"]
    need(a[0] == n and a[1] * n == a[2] and b == [1, B, B])
    total = a[2] + b[2]
    need(cart["total"] == total and cart["steps"] == [B if reverse else a[2], total])
    need(cart["raw"] == [[6, a[1] * 10**6], [6, B * 10**6]])
    return total


def cart_truth(rows):
    pair = []
    single = []
    for row in rows:
        q, s, one = row["carts"]
        total = cart_amount(s, 2, True)
        need(total == cart_amount(q, 2, False))
        pair.append(total)
        single.append(cart_amount(one, 1, False))
    return pair, single


def boundaries(truth):
    return sorted({FOCUS} | {x + d for x in truth for d in (-1, 0, 1)})


def opportunities(values, caps):
    return {
        (index, cap)
        for index, (before, now) in enumerate(pairwise(values), 2)
        if before is not None and now is not None
        for cap in caps
        if before > cap >= now
    }


def score(truth, quotes, caps):
    need(len(truth) == len(quotes))
    wanted = opportunities(truth, caps)
    selected = opportunities(quotes, caps)
    exact = {(i, c) for i, c in selected & wanted if truth[i - 1] == quotes[i - 1]}
    return {
        "correct": sum(a == b for a, b in zip(truth, quotes, strict=True)),
        "wrong": sum(
            a != b and b is not None for a, b in zip(truth, quotes, strict=True)
        ),
        "unknown": quotes.count(None),
        "due": len(wanted),
        "hit": len(exact),
        "false": len(selected - exact),
        "miss": len(wanted - exact),
    }


def compare(truth, quotes):
    return {
        "boundary": score(truth, quotes, boundaries(truth)),
        "focus": score(truth, quotes, [FOCUS]),
    }


def fragility(rows, truth, kind):
    """One intervention per replay. Never change the evaluation carts."""
    trials = []
    fallback = []
    for i, row in enumerate(rows):
        original = row["surface"]
        if not original:
            continue
        if kind == "blank":
            value = ""
        elif kind == "malformed":
            value = original.replace("%", "%%")
        elif kind == "currency":
            value = original.replace("&#8361;", "₩")
        elif kind == "stale":
            if i == 0:
                continue
            value = rows[i - 1]["surface"]
            if not value or value == original:
                continue
        else:
            raise ValueError("Unknown intervention")
        changed = rows.copy()
        changed[i] = row | {"surface": value}
        predicted = public(changed, True)
        trials.append((i + 1, compare(truth, predicted), predicted[i] is None))
        confirmed, probes = confirm_missing(changed)
        fallback.append((score(truth, confirmed, boundaries(truth)), probes))
    return {
        "positions": [i for i, _, _ in trials],
        "paused": sum(pause for _, _, pause in trials),
        "fallback": {
            "carts": sum(count for _, count in fallback),
            **{
                key: sum(s[key] for s, _ in fallback)
                for key in ("wrong", "hit", "miss", "false")
            },
        },
        "affected": sum(
            s["boundary"]["miss"] + s["boundary"]["false"] > 0 for _, s, _ in trials
        ),
        **{
            name: {
                key: sum(s[name][key] for _, s, _ in trials)
                for key in ("wrong", "due", "hit", "miss", "false")
            }
            for name in ("boundary", "focus")
        },
    }


def analyze(data):
    off, on = data["shops"]
    for table, shop in ((False, off), (True, on)):
        need(shop["tables"] is table and len(shop["rows"]) == 16)
        need(shop["versions"] == ["7.2", "11.4.1", "2.6.18", "8.5.4"])
    rows = on["rows"]
    hidden = off["rows"]
    pair, single = cart_truth(rows)
    need(cart_truth(hidden) == (pair, single))
    for x, y in zip(rows, hidden, strict=True):
        need(x["html"] == y["html"] and x["units"] == y["units"] == [A, B])
        need(y["surface"] == "")
    quotes = public(rows, True)
    singles = public(rows, True, 1)
    need(pair == quotes and single == singles)
    conservative = public(rows, True, trust_empty=False)
    # A stronger baseline that never interprets silence. For unknowns only,
    # replay an A-first confirmation and score against the opposite order.
    filled, probes = confirm_missing(rows)

    def changes(seq):
        return [i for i, (a, b) in enumerate(pairwise(seq), 2) if a != b]

    return {
        "versions": on["versions"],
        "changes": {
            "total": changes(pair),
            "single": changes(single),
            "surface": changes([r["surface"] for r in rows]),
            "off_surface": changes([r["surface"] for r in hidden]),
            "html": changes([r["html"] for r in rows]),
            "units": changes([r["units"] for r in rows]),
        },
        "blank": [i for i, r in enumerate(rows, 1) if not r["surface"]],
        "off_manual_nonempty": sum(bool(r["table"]) for r in hidden),
        "cart_if_blank_count": probes,
        "boundary_caps": boundaries(pair),
        "by_cap": {str(c): len(opportunities(pair, [c])) for c in boundaries(pair)},
        "focus_at": [i for i, _ in sorted(opportunities(pair, [FOCUS]))],
        "single_caps": boundaries(single),
        "tests": {
            "enabled": compare(pair, quotes),
            "single": compare(single, singles),
            "off": compare(pair, public(hidden, False)),
            "wrongly_assume_on": compare(pair, public(hidden, True)),
            "ignore_quantity": compare(pair, list(map(ignore_quantity, rows))),
            "single_html_twice": compare(pair, list(map(single_html, rows))),
            "empty_unknown": compare(pair, conservative),
            "cart_if_blank": compare(pair, filled),
        },
        "interventions": {
            name: fragility(rows, pair, name)
            for name in ("blank", "malformed", "currency", "stale")
        },
    }


if __name__ == "__main__":
    print(json.dumps(analyze(frozen()), sort_keys=True, indent=2))
