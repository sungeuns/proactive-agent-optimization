"""Counterexample to treating two personal quotes as proof about a whole sale."""

import argparse
import json

from tools.sale_times import require

from . import ledger_woo as lab
from . import next_woo as sale

REPORT = lab.REPORT.with_name("ledger-woo-gap.json")
VARIATIONS = {
    "fee": (97500, "packing", "standard"),
    "shipping": (99000, "standard", "waiver"),
    "coupon": (99000, "standard", "voucher"),
}


def options(case, stage):
    _, regular, temporary = VARIATIONS[case]
    if stage == "B":
        return {"steady": "standard", "transient": "standard"}
    return {"steady": regular, "transient": temporary if stage == "inside" else regular}


def run(shop, case, direction):
    price = VARIATIONS[case][0]
    signup = shop.snap("signup", sale.CLEAR)
    grant = sale.stamp()
    rows = [signup]
    for stage in ("A", "inside", "last", "B"):
        if stage == "A":
            row = lab.step(shop, stage, price, grant, ("standard",))
        elif stage == "B":
            off = shop.snap("off", sale.CLEAR)
            rows.append(off)
            row = lab.step(shop, stage, 97500, off["done"], ("standard",))
        else:
            row = shop.snap(stage)
        pair = {
            name: shop.pool.submit(shop.ask, "ledger_woo", op="quote", choice=choice)
            for name, choice in list(options(case, stage).items())[::direction]
        }
        row["pair"] = {k: v.result() for k, v in pair.items()}
        rows.append(row)
    return {"grant": grant, "rows": rows}


def measure():
    shops = []
    for direction in (1, -1):
        with lab.store() as shop:
            cases = {
                name: run(shop, name, direction)
                for name in list(VARIATIONS)[::direction]
            }
            shops.append(
                {
                    "cases": cases,
                    "version": shop.ask("versions"),
                    "orders": shop.ask("orders")["count"],
                }
            )
    return {"shops": shops}


def grade(data):
    n = calls = 0
    require(len(data["shops"]) == 2)
    for store, direction in zip(data["shops"], (1, -1), strict=True):
        require(store["orders"] == 0 and store["version"]["woocommerce"] == "11.4.1")
        require(list(store["cases"]) == list(VARIATIONS)[::direction])
        prior = 0
        seen = set()
        for case, seq in store["cases"].items():
            amount = VARIATIONS[case][0]
            rows = seq["rows"]
            require(
                [r["name"] for r in rows]
                == ["signup", "A", "inside", "last", "off", "B"]
            )
            signup, a, mid, last, off, b = rows
            require(lab.verify_row(signup, 111000, prior, ()) <= seq["grant"])
            prior = seq["grant"]
            require(sale.uid(a) != sale.uid(b))
            require(not seen.intersection({sale.uid(a), sale.uid(b)}))
            seen.update((sale.uid(a), sale.uid(b)))
            for row in (a, mid, last, off, b):
                name = row["name"]
                if name == "off":
                    prior = lab.verify_row(row, 111000, prior, ())
                    continue
                unit = 97500 if name == "B" else amount
                if name in ("A", "B"):
                    prior = lab.verify_row(row, unit, prior, ("standard",))
                else:
                    require(
                        row["put"] is None and prior <= row["began"] and sale.check(row)
                    )
                    require(row["api"]["sha256"] == a["api"]["sha256"])
                    require(row["html"]["text_sha256"] == a["html"]["text_sha256"])
                    require(row["html"]["offer_sha256"] == a["html"]["offer_sha256"])
                    require(
                        sale.uid(row) == sale.uid(a)
                        and row["cart"]["values"] == a["cart"]["values"]
                    )
                    prior = row["done"]
                quotes = row["pair"]
                expected = options(case, name)
                require(set(quotes) == set(expected))
                for key, q in quotes.items():
                    lab.verify_quote(q, unit, expected[key])
                    require(
                        prior <= q["began"] <= q["done"] < row["admin"]["to"] * 1000
                    )
                    calls += len(q["calls"])
                prior = max(q["done"] for q in quotes.values())
                require(
                    (quotes["steady"]["sha256"] == quotes["transient"]["sha256"])
                    == (name != "inside")
                )
            require(len({r["pair"]["steady"]["sha256"] for r in (a, mid, last)}) == 1)
            require(
                min(r["pair"]["steady"]["total"] for r in (a, mid, last)) > lab.LIMIT
            )
            require(mid["pair"]["transient"]["total"] <= lab.LIMIT)
            require(all(q["total"] == lab.LIMIT for q in b["pair"].values()))
            n += 1
    return {"pairs": n, "paired_carts": n * 8, "paired_requests": calls, "conflicts": n}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = measure()
        grade(data)
        REPORT.write_bytes(sale.lab.clock.compact(data) + b"\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))
