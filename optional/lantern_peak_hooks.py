"""Measure real WooCommerce save signals against independent guest carts."""

import argparse
import hashlib
import json
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/lantern-peak-hooks.json"
ROLE = """
if ($role==='peak_hooks') {require __DIR__.'/../lantern_peak_hooks.php';exit(1);}
if ($role==='lead_woo' && $input['op']==='prepare') {
    require __DIR__.'/../lantern_rollcall.php';exit(1);
}
"""
OPS = [
    "baseline",
    "free",
    "paid",
    "paid",
    "zero",
    "paid",
    "drop",
    "unchanged",
    "out",
    "back",
    "restore",
    "compound",
    "restore",
    "paid",
    "sale",
    "elapsed",
    "expire",
    "free",
    "zero",
]


def sources():
    return {
        name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
        for name in (
            "research/lantern-peak-hooks-plan.ko.md",
            "optional/lantern_peak_hooks.php",
            "optional/lantern_rollcall.php",
            "optional/lead_woo.py",
            "optional/lead_woo.php",
            "optional/woo/bootstrap.php",
            "optional/woo/runtime.py",
            "optional/woo/patch.php",
            "optional/woo/fixture.php",
            "optional/woo/hooks.php",
        )
    }


def collect():
    from . import lead_woo as woo

    rt = woo.runtime
    unpack = rt.unpack
    database = rt.database

    def place(dest):
        for name in (
            "wordpress/wp-content/plugins/woocommerce/assets",
            "wordpress/wp-includes/js",
            "wordpress/wp-admin/js",
            "wordpress/wp-content/themes",
            "opcache",
        ):
            path = dest / name
            target = Path(space) / name
            target.mkdir(parents=True)
            path.parent.mkdir(exist_ok=True, parents=True)
            if name == "opcache":
                path.rmdir()
            path.symlink_to(target, target_is_directory=True)
        unpack(dest)

    @contextmanager
    def disk(dest, location, exe, env):
        with tempfile.TemporaryDirectory(
            dir=ROOT / "artifacts", prefix="peak-hooks-db-"
        ) as tmp:
            (dest / "db").symlink_to(tmp, target_is_directory=True)
            with database(dest, location, exe, dict(env, TMPDIR=tmp)) as pwd:
                yield pwd

    with (
        tempfile.TemporaryDirectory(
            dir=ROOT / "artifacts", prefix="peak-hooks-static-"
        ) as space,
        patch.object(rt, "unpack", place),
        patch.object(rt, "database", disk),
        patch.object(woo, "ROLE", ROLE + woo.ROLE),
        patch.object(woo, "PRICES", {"LOC01": 100000}),
        woo.shop() as (ask, _, _),
    ):
        doc = {"source": sources(), "versions": ask("versions"), "rows": []}
        ask("terms", cost=3000, threshold=120000)
        for op in OPS:
            if op == "elapsed":
                due = doc["rows"][-1]["job"]["due"]
                time.sleep(max(0, due + 1.1 - time.time()))
            row = ask("peak_hooks", op=op)
            row["guest"] = ask("peak_hooks", op="read")
            row["cart"] = ask("lead_woo", op="cart", id=10)
            row["cart_finished"] = int(time.time())
            doc["rows"].append(row)
        doc["orders"] = ask("orders")["count"]
        return doc


FIRST = "d45f9544b6a10a34bb83360137fcc5d53280d5bab032545ab08b21603166c125"
RECORDED = "c37538ebe7868067ec479ed05b78aaa6b20ecce11618b24f40a2be8a39969632"
PRODUCT = "woocommerce_update_product"
MAPPING = [
    "woocommerce_process_product_meta",
    PRODUCT,
    "woocommerce_update_product_variation",
]


def check(ok):
    if not ok:
        raise ValueError("Unexpected WooCommerce hook evidence")


def total(snapshot):
    unit, stock, flat, minimum = snapshot
    if stock == "outofstock":
        return None
    check(stock == "instock")
    return unit + (flat if unit < minimum else 0)


def entered(value):
    return value is not None and value <= 100000


def changes(series):
    return {i for i in range(1, len(series)) if series[i] != series[i - 1]}


def quote(guest):
    return total([guest["view"], *guest["meta"][1:]])


def analyze(rows):
    carts = [r["cart"].get("total") for r in rows]
    inside = list(map(entered, carts))
    changed = changes(carts)
    edges = changes(inside)
    entries = {i for i in edges if inside[i]}
    price_only = {i for i in edges if None not in carts[i - 1 : i + 1]}
    # Between two requests only the last accepted projection may be compared.
    triggers = {
        k: []
        for k in [
            "save_post_product",
            "product",
            "product.updated",
            "shipping",
            "combined",
            "combined_due",
        ]
    }
    bad = []
    transient = []
    previous_due = None
    inline = inside[0]
    false_entries = []
    for i, r in enumerate(rows):
        if not i:
            continue
        hits = []
        for name, snapshot in r["events"]:
            if name == "save_post_product":
                triggers[name].append(i)
            if name == PRODUCT:
                triggers["product"].append(i)
            elif name.startswith("updated_option/"):
                triggers["shipping"].append(i)
            else:
                continue
            hits.append(total(snapshot))
        triggers["product.updated"].extend([i] * len(r["eligible"]))
        triggers["combined"].extend([i] * len(hits))
        triggers["combined_due"].extend([i] * len(hits))
        if previous_due is not None and r["job"] and r["job"]["now"] > previous_due:
            triggers["combined_due"].append(i)
            previous_due = None
        if hits and r["guest"]["sale"]:
            previous_due = r["guest"]["end"]
        for value in hits:
            if not inline and entered(value) and i not in entries:
                false_entries.append(i)
            inline = entered(value)
            if value != carts[i]:
                bad.append(i)
            if entered(value) != inside[i] and inside[i - 1] == inside[i]:
                transient.append(i)
    coverage = {}
    for k, signals in triggers.items():
        steps = set(signals)
        # Replay the revision history seen by a consumer of this signal.
        last = entered(quote(rows[0]["guest"]))
        seen = set()
        for i in sorted(steps):
            current = entered(quote(rows[i]["guest"]))
            if last != current:
                seen.add(i)
            last = current
        coverage[k] = {
            "replayed_edges": len(seen & edges),
            "replayed_entries": len(seen & entries),
            "delayed_edges": len(seen - edges),
            "calls": len(signals),
            "requests": len(steps),
            "changed": len(steps & changed),
            "edges": len(steps & edges),
            "entries": len(steps & entries),
            "amount_edges": len(steps & price_only),
            "unchanged": len(steps - changed),
        }
    return {
        "carts": len(rows),
        "changed": len(changed),
        "edges": len(edges),
        "entries": len(entries),
        "amount_edges": len(price_only),
        "coverage": coverage,
        "inline_mismatches": bad,
        "inline_false_entries": false_entries,
        "transient_crossings": transient,
        "stored_mismatches": [
            i for i, r in enumerate(rows) if total(r["after"]) != carts[i]
        ],
        "latest_only_missed_entries": len(entries) - int(inside[-1] and not inside[0]),
    }


def verify(doc):
    rows = doc["rows"]
    check(doc["source"] == sources() and doc["orders"] == 0)
    check(
        doc["versions"]["woocommerce"] == "11.4.1"
        and doc["versions"]["wordpress"] == "7.2"
    )
    check([r["op"] for r in rows] == OPS)
    due = rows[14]["job"]["due"]
    check(
        type(due) is int and rows[14]["cart_finished"] < due < rows[15]["cart_finished"]
    )
    for i, row in enumerate(rows):
        check(row["mapping"] == MAPPING)
        check(row["eligible"] == [v for k, v in row["events"] if k == PRODUCT])
        if i:
            check(row["before"] == rows[i - 1]["after"])
            check(row["cart_finished"] >= rows[i - 1]["cart_finished"])
        job = row["job"]
        if 14 <= i <= 16:
            check(job["due"] == due and job["now"] <= row["cart_finished"])
            check(job["status"] == ("complete" if i == 16 else "pending"))
            check(job["now"] < due if i == 14 else job["now"] > due)
        else:
            check(job is None)
        guest = row["guest"]
        check(guest["events"] == [] and guest["meta"] == row["after"])
        check(guest["edit"] == guest["meta"][0] and guest["sale"] is (i == 14))
        check(guest["end"] == (due if i >= 14 else None))
        check(guest["stock"] is (guest["meta"][1] == "instock"))
        # Independent quote based on view context, no stored-price fallback.
        unit = guest["view"]
        expected = quote(guest)
        if expected is None:
            check(
                row["cart"]
                == {
                    "status": "rejected",
                    "code": 400,
                    "error": "woocommerce_rest_product_out_of_stock",
                }
            )
        else:
            check(
                row["cart"]
                == {
                    "status": "added",
                    "id": 10,
                    "sku": "LOC01",
                    "currency": "KRW",
                    "decimals": 0,
                    "unit": unit,
                    "shipping": expected - unit,
                    "fee": 0,
                    "tax": 0,
                    "total": expected,
                }
            )
    core = [
        {k: r[k] for k in ("op", "before", "after", "cart", "events")} for r in rows
    ]
    check(
        hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest() == FIRST
    )
    return analyze(rows)


def recorded():
    raw = OUT.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == RECORDED)
    return verify(json.loads(raw))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", type=Path)
    args = cli.parse_args()
    if args.measure:
        if args.measure.exists():
            cli.error("Use a fresh output file")
        doc = collect()
        with args.measure.open("x") as f:
            json.dump(doc, f, indent=2)
            f.write("\n")
        result = verify(doc)
    else:
        result = recorded()
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
