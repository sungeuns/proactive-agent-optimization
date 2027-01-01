"""Can shared Woo sale history tell whether an earlier personal cart qualified?"""

import argparse
import json
from contextlib import contextmanager
from unittest.mock import patch

from tools.sale_times import require

from . import next_woo as sale

REPORT = sale.REPORT.with_name("ledger-woo.json")
ROLE = """if ($role==='ledger_woo' || ($role==='next_woo' && $input['op']==='ledger_put')) {
    require __DIR__.'/../ledger_woo.php';exit(1);
}
"""
LIMIT = 100000
PRICES = (93000, 97500, 99000, 100000, 104000)
CHOICES = ("standard", "express", "waiver", "packing", "one", "voucher")


@contextmanager
def store():
    native = sale.lab.native
    with patch.object(native, "ROLE", native.ROLE + ROLE), sale.store() as shop:
        yield shop


def step(shop, label, amount, after, choices):
    sale.wait((after // 1000 + 1) * 1000 + 30)
    start = sale.stamp() // 1000
    fields = sale.terms(start, start + 300, amount)
    put = shop.ask("next_woo", op="ledger_put", fields=fields)
    row = shop.snap(label)
    row["put"] = {"requested": fields, **put}
    pending = {
        key: shop.pool.submit(
            shop.ask,
            "ledger_woo",
            op="quote",
            choice=key if label == "A" else "standard",
        )
        for key in choices
    }
    row["guests"] = {key: job.result() for key, job in pending.items()}
    return row


def run(shop, price, choices):
    signup = shop.snap("signup", sale.CLEAR)
    grant = sale.stamp()
    a = step(shop, "A", price, grant, choices)
    off = shop.snap("off", sale.CLEAR)
    b = step(shop, "B", 97500, off["done"], choices)
    return {"grant": grant, "rows": [signup, a, off, b]}


def measure():
    shops = []
    for direction in (1, -1):
        with store() as shop:
            cases = [run(shop, p, CHOICES[::direction]) for p in PRICES[::direction]]
            shops.append(
                {
                    "cases": cases,
                    "version": shop.ask("versions"),
                    "orders": shop.ask("orders")["count"],
                }
            )
    return {"shops": shops}


def digest(value):
    require(
        type(value) is str
        and len(value) == 64
        and all(k in "0123456789abcdef" for k in value)
    )


def verify_quote(q, amount, choice):
    """Check the captured response against independent local arithmetic."""
    money = ("unit", "net", "discount", "shipping", "fee", "total")
    require(set(q) == set(money) | {"method", "calls", "began", "done", "sha256"})
    require(all(type(q[k]) is int and q[k] >= 0 for k in money))
    digest(q["sha256"])
    discount = {"one": 1, "voucher": 10000}.get(choice, 0)
    require(q["calls"] == [200, 200, 201] + ([200] if discount else []))
    require(q["unit"] == amount and q["discount"] == discount)
    require(q["net"] == q["unit"] - q["discount"])
    require(q["fee"] == (2200 if choice == "packing" else 0))
    free = amount - discount >= 100000
    rate = {"express": 4000, "waiver": 0}.get(choice, 2500)
    require(q["method"] == ("free_shipping" if free else "flat_rate"))
    require(q["shipping"] == (0 if free else rate))
    require(q["total"] == q["net"] + q["fee"] + q["shipping"])


def verify_row(row, amount, prior, choices):
    """Check a shared observation and each subsequent fresh guest cart."""
    put = row["put"]
    require(prior <= put["began"] <= put["saved"] <= row["began"])
    require(
        put["events"] and all(put["began"] <= t <= put["saved"] for t in put["events"])
    )
    api, html, cart, admin = (row[k] for k in ("api", "html", "cart", "admin"))
    digest(api["sha256"])
    digest(html["text_sha256"])
    digest(html["offer_sha256"])
    require(api["unit"] == api["sale_price"] == admin["stored"] == amount)
    if amount == 111000:
        require(put["requested"] == sale.CLEAR and not sale.check(row))
        require("guests" not in row and admin["instance"] is None)
        return row["done"]
    require(api["active"] is True and not api["timing_fields"])
    require(admin["unit"] == admin["sale"] == amount)
    require(
        all(row["began"] <= r["at"] <= row["done"] for r in (api, html, cart, admin))
    )
    start, end = admin["from"], admin["to"]
    require(prior < start * 1000 <= put["began"] and end == start + 300)
    require(put["requested"] == sale.terms(start, end, amount))
    require(
        html["visible_prices"] == [111000, amount]
        and int(html["offer"]["price"]) == amount
    )
    require(
        sale.iso(html["offer"]["validFrom"]) == start
        and sale.iso(html["offer"]["validThrough"]) == end
    )
    w = cart["window"]
    require(w["campaign"] == "lamp" and w["from"] == start and w["until"] == end)
    require(type(w["instance"]) is int and w["instance"] == admin["instance"] > 0)
    require(row["began"] // 1000 <= w["read"] <= row["done"] // 1000)
    guests = row["guests"]
    require(tuple(guests) == choices)
    for choice, q in guests.items():
        require(row["done"] <= q["began"] <= q["done"] < end * 1000)
        verify_quote(q, amount, choice if row["name"] == "A" else "standard")
    standard = guests["standard"]
    require(cart["values"] == [amount, standard["shipping"], 0, standard["total"]])
    return max(q["done"] for q in guests.values())


def bounds(unit, max_discount):
    """True allows B, False disqualifies B, None requires more evidence."""
    if unit - max_discount > LIMIT:
        return True
    if unit + 4000 + 2200 <= LIMIT:
        return False
    return None


def outcome(send, should_send):
    if send is None:
        return "hold"
    if send:
        return "first" if should_send else "later"
    return "missed" if should_send else "suppressed"


def grade(data):
    from collections import Counter, defaultdict

    require(len(data["shops"]) == 2)
    stats = Counter()
    results = defaultdict(Counter)
    for shop, direction in zip(data["shops"], (1, -1), strict=True):
        require(shop["orders"] == 0 and shop["version"]["woocommerce"] == "11.4.1")
        require(len(shop["cases"]) == len(PRICES))
        choices = CHOICES[::direction]
        prev = 0
        identities = set()
        for case, price in zip(shop["cases"], PRICES[::direction], strict=True):
            require([r["name"] for r in case["rows"]] == ["signup", "A", "off", "B"])
            signup, a, off, b = case["rows"]
            require(verify_row(signup, 111000, prev, choices) <= case["grant"])
            after = verify_row(a, price, case["grant"], choices)
            gap = verify_row(off, 111000, after, choices)
            prev = verify_row(b, 97500, gap, choices)
            for event in (a, b):
                ident = sale.uid(event)
                require(ident not in identities)
                identities.add(ident)
            require(len({r["sha256"] for r in b["guests"].values()}) == 1)
            labels = []
            for name, earlier in a["guests"].items():
                current = b["guests"][name]
                require(current["total"] == LIMIT)
                first = earlier["total"] > LIMIT
                labels.append(first)
                stats.update(
                    guests=2,
                    guest_requests=len(earlier["calls"]) + len(current["calls"]),
                )
                guesses = {
                    "current_only": True,
                    "unit_only": price > LIMIT,
                    "standard_cart": a["cart"]["values"][-1] > LIMIT,
                    "bounded": bounds(price, 10000),
                    "past_quote": earlier["net"] + earlier["shipping"] + earlier["fee"]
                    > LIMIT,
                }
                if earlier["discount"] == 0:
                    guesses["no_discount_bounds"] = bounds(price, 0)
                if name == "standard":
                    guesses["known_tariff"] = (
                        price + (2500 if price < 100000 else 0) > LIMIT
                    )
                for label, send in guesses.items():
                    results[label][outcome(send, first)] += 1
            yes = sum(labels)
            no = len(labels) - yes
            stats.update(
                groups=1,
                ambiguous=int(yes > 0 and no > 0),
                first=yes,
                later=no,
                unlike_pairs=yes * no,
                minimum_binary_errors=min(yes, no),
            )
    return {"counts": dict(stats), "rules": {k: dict(v) for k, v in results.items()}}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        result = measure()
        grade(result)
        REPORT.write_bytes(sale.lab.clock.compact(result) + b"\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))
