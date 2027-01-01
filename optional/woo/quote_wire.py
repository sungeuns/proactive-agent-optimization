"""Compare complete and projected Store API responses with in-store calculation."""

import argparse
import json
from itertools import product
from statistics import median

from . import turns_batch as lab
from .prices import require
from .quote_http import Guest

OUT = lab.RESULT.with_name("quote-wire.json")
STEP = lab.runtime.ROOT / "artifacts/quote-wire-progress.json"
WAYS = ("serial", "batch", "fields_serial", "fields_batch", "full", "quote")
SAMPLES = tuple(product(lab.PRICES, (False, True), lab.ZONES, ("save10",))) + tuple(
    product(
        (100000,), (False,), lab.ZONES, ("one", "ended", "private", "notissued", "out")
    )
)
KEYS = (
    "send_head",
    "send_body",
    "get_head",
    "get_body",
    "expanded",
    "elapsed_us",
    "callbacks",
    "startup_sql",
    "sql",
    "cpu_us",
)


def order(i, rep):
    pairs = list(product((False, True), WAYS))
    j = (i * 5) % len(pairs)
    shift = pairs[j:] + pairs[:j]
    return shift[::-1] if rep else shift


def use(g, method, price, zone, code):
    if method in ("quote", "full", "keep"):
        return g.preview(method, zone, code)
    status, p = g.call(f"products/{g.pid}")
    require(
        status == 200
        and p["id"] == g.pid
        and p["sku"] == "UTC"
        and p["type"] == "simple"
        and p["prices"]["price"] == str(price),
        "Wrong product",
    )
    if not p["is_in_stock"] or not p["is_purchasable"] or p["is_on_backorder"]:
        return {"status": "unavailable"}
    g.begin()
    row = g.writes(zone, code, method.removeprefix("fields_"))
    return row["quote"] or {"status": "coupon_rejected"}


def measure(smoke=False):
    require(smoke or not OUT.exists(), "Existing report")
    count = [0]
    rows = []
    handles = set()
    with lab.fixture(quote_lab=True) as (ask, pid, port, key, metrics):

        def make(compress=False, fields=False):
            return Guest(port, key, pid, metrics, count, compress, fields)

        # Preserve the initial guest and verify it after many unrelated requests.
        sentinel = make()
        opened = use(sentinel, "batch", 100000, "KR", "save10")
        handles.add(sentinel.headers["Cart-Token"])
        baseline = sentinel.trace[-1]["sessions"]
        keep = make()
        require(use(keep, "keep", 100000, "KR", "save10") == opened, "Unclosed control")
        leak = keep.trace[-1]["sessions"]
        previous = leak
        for rep in range(1 if smoke else 2):
            for i, (price, flag, zone, coupon) in enumerate(SAMPLES):
                if smoke and i not in (0, 12, 13, 14, 15, 16):
                    continue
                code = "save10" if coupon == "out" else coupon
                stock = coupon != "out"
                ask("update", id=pid, stock=stock, price=price)
                ask("zones", op="set", country=zone, before_coupon=flag)
                reference = ask("rest", id=pid, coupon=code, **lab.address(zone))
                if reference["status"] != "ready":
                    reference = {"status": reference["status"]}
                runs = []
                for compressed, method in order(i, rep):
                    g = make(compressed, method.startswith("fields_"))
                    amount = use(g, method, price, zone, code)
                    if "Cart-Token" in g.headers:
                        token = g.headers["Cart-Token"]
                        require(token not in handles, "Duplicate guest")
                        handles.add(token)
                    require(
                        amount == reference,
                        f"Different quote {i} {method} {amount['status']} vs {reference['status']}",
                    )
                    runs.append(
                        {
                            "zip": compressed,
                            "mode": method,
                            "answer": amount,
                            "calls": g.trace,
                        }
                    )
                    previous = g.trace[-1]["sessions"]
                rows.append(
                    {
                        "sample": i,
                        "repeat": rep,
                        "case": [price, flag, zone, coupon],
                        "reference": reference,
                        "runs": runs,
                    }
                )
                print(
                    rep,
                    i,
                    price,
                    zone,
                    coupon,
                    reference.get("total", reference["status"]),
                    previous,
                    flush=True,
                )
                if not smoke:
                    from optional.native_trials import publish

                    publish(STEP, lab.canonical(rows))
        ask("update", id=pid, stock=True, price=100000)
        ask("zones", op="set", country="KR", before_coupon=False)
        restored = sentinel.resume("KR", "save10")
        invalid = []
        for marker in ("token", "nonce", "cookie", "unknown", "budget"):
            g = make()
            payload = {"sku": "UTC", "zone": "KR", "coupon": "save10", "ref": "a" * 24}
            if marker == "budget":
                payload["ceiling"] = 100000
            elif marker == "unknown":
                payload["sku"] = "OTHER"
            else:
                g.headers[
                    {"token": "Cart-Token", "nonce": "Nonce", "cookie": "Cookie"}[
                        marker
                    ]
                ] = "test"
            status, body = g.call("lab-quote", payload)
            require(status == 400 and not body, "Expected refusal")
            invalid.append(g.trace[-1])
        return {
            "versions": ask("versions"),
            "baseline": baseline,
            "leak": leak,
            "sentinel": [opened, restored],
            "invalid": invalid,
            "rows": rows,
            "orders": ask("orders")["count"],
            "sessions": previous,
            "requests": count[0],
            "independent": len(handles),
        }


def totals(runs):
    stats = {k: sum(e[k] for v in runs for e in v["calls"]) for k in KEYS}
    stats["http"] = sum(len(v["calls"]) for v in runs)
    stats["wire"] = sum(stats[k] for k in KEYS[:4])
    stats["micros"] = median(sum(e["elapsed_us"] for e in v["calls"]) for v in runs)
    stats["fresh_product"] = sum(
        sum(e[k] for k in KEYS[:4])
        for v in runs
        for e in v["calls"]
        if e["route"] == "product"
    )
    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--measure", action="store_true")
    opts = parser.parse_args()
    if opts.smoke or opts.measure:
        data = measure(opts.smoke)
        if opts.measure:
            with OUT.open("xb") as dst:
                dst.write(lab.canonical(data))
    else:
        data = json.loads(OUT.read_bytes())
    for compressed, method in product((False, True), WAYS):
        rows = [
            v
            for r in data["rows"]
            if r["sample"] < 12
            for v in r["runs"]
            if v["zip"] == compressed and v["mode"] == method
        ]
        print(compressed, method, totals(rows))
