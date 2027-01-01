"""Closed, offline two-interest replay. No user identifiers, networking or orders."""

from . import offerwatch_renew_headroom as w

need, KEYS = w.require, w.KEYS
ARMS = (
    "html",
    "offers",
    "flag",
    "repair",
    "refresh",
    "four",
    "bundle",
    "amend",
    "last",
)
ALL = 65535
STABLE = (ALL, 1, 0x8000, 0x00FF, 0x5555, 0x2222)
PAIRS = (
    (ALL, 0x03FF),
    (0x8000, 0x0010),
    (0, 0x8800),
    (0x00FF, ALL),
    (0x5555, 0xAAAA),
    (ALL, 0),
)


def states(j):
    need(type(j) is int and 0 <= j < 20)
    if j < 6:
        return (STABLE[j],) * 3
    if j < 18:
        a, z = PAIRS[j % 6]
        return (a, z, z) if j < 12 else (a, a, z)
    return (0,) * 3 if j == 18 else (ALL, ALL, ALL)


def watch(j, g):
    states(j)
    need(type(g) is int and g in (0, 1))
    if not g:
        return (ALL if j % 2 == 0 else 0xFF00), 100000
    return sum(
        1 << ((7 * i + 3 * j + 1) % 16) for i in range((1, 4, 8, 12, 16)[j % 5])
    ), 98300 if j % 3 == 2 else 100000


def order(rows, mask, cap):
    need(type(mask) is int and 0 < mask <= ALL and type(cap) is int and cap >= 0)
    prices = {}
    for p, k, ok in rows:
        need(
            k in KEYS
            and k not in prices
            and type(ok) is bool
            and type(p) is int
            and 0 < p < 10**10
        )
        prices[k] = (p, ok)
    need(set(prices) == set(KEYS))
    values = sorted(
        (p, k)
        for k, (p, ok) in prices.items()
        if ok and p + 4000 <= cap and mask & (1 << KEYS.index(k))
    )
    return [k for _, k in values]


def fresh(rows, mask, cap):
    out = []
    for row in rows:
        k = row["sku"]
        p = row["prices"]
        need(
            p["currency_code"] == "KRW"
            and p["currency_minor_unit"] == 0
            and type(p["price"]) is str
            and p["price"].isascii()
            and p["price"].isdigit()
        )
        flag = row["extensions"]["ow_lab"]["can_add_one"]
        need(type(flag) is bool)
        ok = (
            flag
            and row["on_sale"] is True
            and row["is_in_stock"] is True
            and row["is_purchasable"] is True
            and row["is_on_backorder"] is False
            and row["add_to_cart"]["maximum"] == 1
        )
        out.append([int(p["price"]), k, ok])
    return order(out, mask, cap)


def commands(snapshot, j, g, end):
    args = watch(j, g)
    ranks = {
        k: order(w.rows(w.publish(snapshot, k), k, end), *args)
        for k in ("html", "offers", "property")
    }
    need(ranks["offers"] == ranks["html"])
    return ranks


def initial(arm, ranks, live):
    need(arm in ARMS)
    if arm == "last":
        return []
    if arm in ("bundle", "four"):
        return ranks["offers"][: 4 if arm == "four" else 16]
    if arm in ("refresh", "amend"):
        return live[:1]
    return ranks[arm if arm in ("html", "offers") else "property"][:1]


def final(arm, earlier, latest, ranks, consent):
    need(arm in ARMS and type(consent) is bool)
    if not consent:
        return [], False
    if arm == "last":
        return ranks["offers"], False
    if arm == "amend" and latest[:1] != earlier:
        return latest[:1], False
    return [], True
