"""Private 20-SKU WooCommerce fixture and independent 2+1 reference calculations."""

from dataclasses import replace
from itertools import permutations
from unittest.mock import patch

from . import lantern_duet_shop as lab
from .lantern_duet_run import e, require, shop, t, x

PHP = "optional/lantern_blend.php"
CATALOG = tuple(range(51, 71))
DESC = CATALOG[::-1]


def router(dest, source):
    # Reuse the local two-line batch allowlist. Install only the Blend coupon filter.
    with patch.object(lab, "PHP", PHP):
        return lab.router(dest, source)


def control(ask, client, op, **args):
    ask("versions", blend={"op": op, **args})
    log = shop.store.read(client.metrics.with_name("blend.json"))
    require(log["op"] == op, "Unexpected control")
    return log


def watches(ids, start, ordering, budget):
    return tuple(
        replace(
            e.base.watch_for(
                {"id": ids[i - 1], "sku": f"TEA-{i}"}, start, {"kind": "add"}
            ),
            ceiling=budget,
            until=start + 600000,
        )
        for i in ordering
    )


def raw(entry, page):
    from copy import deepcopy

    data = deepcopy(entry["data"])
    html = data["content"]["rendered"]
    require(html.endswith("\n"), "WordPress formatting")
    data["content"]["rendered"] = html[:-1]
    return page.merchant, page.path(), True, data


def publish(ask, client, source, mode):
    html = t.render(t.terms(source, mode), mode, public=True)
    return x.command(ask, client, "static", html=html)


def exact_price(i):
    return 104200 + (i - 51) * 100


def reference(order, members, limit, budget):
    for rank, (i, j) in enumerate(permutations(order, 2)):
        price = 2 * exact_price(i) + exact_price(j)
        total = price - 5000 * (limit or 3)
        if i in members and j in members and total <= budget:
            return rank, i, j, price, total
    return None


def lines(ids, i, j):
    return tuple(sorted(((ids[i - 1], f"TEA-{i}", 2), (ids[j - 1], f"TEA-{j}", 1))))
