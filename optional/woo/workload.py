"""Measure saved settings, product lists and fresh and persistent guest carts."""

import argparse
import hashlib
import json
import random
import time
from pathlib import Path
from statistics import median, quantiles

from tools.pack_woo import price_package

from .prices import price, publish, require, stop
from .reader import SKU

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "results/woo-workload.json"
SIGNAL = ROOT / "results/woo-terms-signal.json"
REVISION = ROOT / "results/woo-terms-revision.json"
OPS = ("price", "terms", "attached", "single_attached", "fresh", "resume")


def collect(ask, product, order):
    rows = {}
    for name in order:
        begin = time.monotonic_ns()
        response = ask("workload", op=name, id=product)
        response["wall_us"] = (time.monotonic_ns() - begin) // 1000
        rows[name] = response
    return rows


def check(rows, product, amount, before):
    settings = {"fee": 15000, "before_coupon": before, "minimum": 100000}
    shipping = 0 if amount - (0 if before else 10000) >= 100000 else 15000
    quote = {"shipping": shipping, "total": amount + shipping - 10000}
    for name in ("terms", "attached", "single_attached"):
        require(rows[name]["terms"] == settings, "Wrong market terms")
    for name in ("price", "attached", "single_attached"):
        require(rows[name]["item"] == [product, SKU, amount, 1], "Wrong item")
    require(
        rows["price"]["rows_sha256"] == rows["attached"]["rows_sha256"], "Rows differ"
    )
    for name in ("fresh", "resume"):
        require(rows[name]["quote"] == quote, "Stale or mismatched cart")


def run():
    from .runtime import store

    package = price_package()
    rng = random.Random(1414)
    with store(prices=True) as ask:
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(99)] + [
            {"sku": SKU, "price": 150000}
        ]
        product = ask("seed", items=items, before_coupon=False)["ids"][SKU]
        price(ask, "activate")
        ticket = publish(ask, [i["sku"] for i in items])
        trials = []
        for amount in (100000, 99999):
            ask("terms", before_coupon=False)
            prime = collect(ask, product, ["prime"])["prime"]
            warmup = collect(ask, product, OPS)
            check(warmup, product, 150000, False)
            require(prime["quote"] == warmup["fresh"]["quote"], "Priming failed")
            trial = {"amount": amount, "prime": prime, "warmup": warmup, "samples": []}
            for step in range(28):
                if step in (1, 27):
                    ask("update", id=product, price=amount if step == 1 else 150000)
                if step == 22:
                    ask("terms", before_coupon=True)
                order = rng.sample(OPS, len(OPS))
                rows = collect(ask, product, order)
                check(rows, product, amount if 1 <= step <= 26 else 150000, step >= 22)
                trial["samples"].append({"step": step, "order": order, "rows": rows})
                print(amount, step, [rows[k]["sql"] for k in OPS], flush=True)
            trials.append(trial)
        stop(ask, ticket)
        orders = ask("orders")["count"]
        require(orders == 0 and package == price_package(), "Unexpected store change")
        return {
            "trials": trials,
            "orders": orders,
            "product": product,
            "versions": ask("versions"),
            "plugin_sha256": hashlib.sha256(package).hexdigest(),
        }


# Each starts at enrollment. Only the direct controls may skip public reads.
# The public refresh schedule also serves later subscribers, so allow a reader to
# stop polling after completion separately in the on-demand sensitivity check.
PATHS = {
    "direct_fresh": ((), None, "fresh"),
    "direct_resume": ((), None, "resume"),
    "list_always": (("price",), "always", "fresh"),
    "list_resume": (("price",), "always", "resume"),
    "item_only": (("price",), "item_only", "fresh"),
    "separate": (("price", "terms"), "terms", "fresh"),
    "attached": (("attached",), "terms", "fresh"),
    "attached_resume": (("attached",), "terms", "resume"),
    "single_attached": (("single_attached",), "terms", "fresh"),
    "periodic": (("attached",), "terms_periodic", "fresh"),
    "lost_periodic": (("attached",), "lost_periodic", "fresh"),
    "revision_lost": (("attached",), "revision_lost", "fresh"),
    "cart_lost": (("attached",), "cart_lost", "fresh"),
}
FIELDS = ("sql", "cpu_us", "body_sql", "body_cpu_us", "wall_us", "dispatches")


def validate(data):
    require(data["orders"] == 0, "Order not expected")
    require(
        data["plugin_sha256"] == hashlib.sha256(price_package()).hexdigest(),
        "Wrong plugin",
    )
    require(
        [t["amount"] for t in data["trials"]] == [100000, 99999], "Missing products"
    )
    for trial in data["trials"]:
        require(len(trial["samples"]) == 28, "Incomplete trajectory")
        for step, sample in enumerate(trial["samples"]):
            rows = sample["rows"]
            require(
                sample["step"] == step
                and sorted(sample["order"]) == sorted(OPS)
                and set(rows) == set(OPS),
                "Unexpected measurement",
            )
            check(
                rows,
                data["product"],
                trial["amount"] if 1 <= step <= 26 else 150000,
                step >= 22,
            )
            for name, row in rows.items():
                require(
                    row["op"] == name
                    and all(type(row[k]) is int and row[k] >= 0 for k in FIELDS)
                    and row["sql"] >= row["body_sql"] + row["boot_sql"]
                    and row["cpu_us"] >= row["body_cpu_us"]
                    and row["wall_us"] > 0,
                    "Invalid counters",
                )


def trajectory(data, path, *, stop_early=False):
    """Charge observed costs to each recorded attempt, including dropped responses."""
    feed, lane, cart = PATHS[path]
    source = REVISION if lane in ("revision_lost", "cart_lost") else SIGNAL
    traces = json.loads(source.read_bytes())["trials"]
    public, private, decisions = [], [], []
    for trial, trace in zip(data["trials"], traces, strict=True):
        require(trial["amount"] == trace["amount"], "Unmatched prices")
        delivered = None
        for sample, original in zip(trial["samples"], trace["samples"], strict=True):
            step, rows = sample["step"], sample["rows"]
            require(
                step == original["step"]
                and rows["price"]["rows_sha256"]
                == hashlib.sha256(
                    json.dumps(
                        trace["catalogs"][original["catalog"]], separators=(",", ":")
                    ).encode()
                ).hexdigest()
                and rows["terms"]["terms"] == original["settings"]
                and rows["fresh"]["quote"]["total"] == original["oracle"]["total"],
                "New observation and original trace differ",
            )
            if delivered is not None and stop_early:
                continue
            public.extend(rows[k] for k in feed)
            if lane:
                action = original["lanes"][lane]
                if action["cart"] is None and action["decision"] != "dropped":
                    continue
                accepted = action["decision"] == "recorded"
            else:
                if delivered is not None:
                    continue
                accepted = rows[cart]["quote"]["total"] <= 100000
            # A retained cart still needs creation at enrollment. Its first read
            # uses the fresh quote, including all five REST dispatches.
            private.append(rows[cart if step else "fresh"])
            if accepted:
                require(
                    delivered is None and private[-1]["quote"]["total"] <= 100000,
                    "Inconsistent confirmation",
                )
                delivered = step
        decisions.append(delivered)

    def tally(samples):
        return {
            "calls": len(samples),
            **{key: sum(r[key] for r in samples) for key in FIELDS},
        }

    return {"public": tally(public), "private": tally(private), "records": decisions}


def scale(row, readers, shared):
    """Shared observations require identical scope, freshness and polling times."""
    if type(readers) is not int or readers < 1:
        raise ValueError("Invalid readership")
    return {
        k: (1 if shared else readers) * row["public"][k] + readers * row["private"][k]
        for k in row["public"]
    }


def analyze(data):
    validate(data)
    samples = [s["rows"] for t in data["trials"] for s in t["samples"]]

    def spread(values):
        lower, mid, upper = quantiles(values, n=4, method="inclusive")
        return {"p25": lower, "p50": mid, "p75": upper}

    return {
        "medians": {
            name: {
                k: median(r[name][k] for r in samples) for k in (*FIELDS, "boot_sql")
            }
            for name in OPS
        },
        "paired_attached_minus_price": {
            k: spread([r["attached"][k] - r["price"][k] for r in samples])
            for k in FIELDS
        },
        "embedded_terms_ns": spread([r["attached"]["terms_ns"] for r in samples]),
        "fixed": {k: trajectory(data, k) for k in PATHS},
        "on_demand": {k: trajectory(data, k, stop_early=True) for k in PATHS},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    parser.add_argument(
        "--project", action="store_true", help="Use existing observations"
    )
    args = parser.parse_args()
    data = json.loads(REPORT.read_bytes()) if args.project else run()
    data["analysis"] = analyze(data)
    if args.save:
        REPORT.write_text(
            json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    for method, row in data["analysis"]["fixed"].items():
        print(
            method, row["records"], [scale(row, n, True)["sql"] for n in (1, 10, 100)]
        )
