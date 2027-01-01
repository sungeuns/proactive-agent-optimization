"""Compare one WordPress bootstrap with a separate guest cart per process."""

import argparse
import json
import re
import time
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from . import bounds_store, meter_probe

OUT = meter_probe.OUT.with_name("tray-store.json")
PIN = "bdcb3eff3cd2d57ae5d65114e47a1724ffa1ed00d2cee1729a8f49ee1f205e70"
SKUS = tuple(f"{p}{i}" for p, n in (("A", 5), ("B", 5), ("C", 15)) for i in range(n))
PRICES = (97000, 96000, 95000, 97000, 98000) * 5
CASES = {
    "one": SKUS[:1],
    "five": SKUS[:5],
    "reverseFive": SKUS[:5][::-1],
    "all": SKUS,
    "reverseAll": SKUS[::-1],
    "boundary": SKUS[:5],
    "reverseBoundary": SKUS[:5][::-1],
    "changed": SKUS[:5],
}
BAD = {
    "empty": {"skus": []},
    "duplicate": {"skus": ["A0", "A0"]},
    "unknown": {"skus": ["A0", "C15"]},
    "variation": {"skus": ["BED-QUEEN"]},
    "number": {"skus": [10]},
    "string": {"skus": "A1"},
    "case": {"skus": ["a0"]},
    "long": {"skus": [*SKUS, "A0"]},
    "quantity": {"skus": ["A0"], "quantity": 2},
    "coupon": {"skus": ["A0"], "coupon": "one"},
}


@contextmanager
def store():
    """Only a disposable, local WooCommerce installation, no external route."""
    hook = (
        "if (in_array($role,['tray_seed','tray_sale','tray','tray_stats'],true)) { require "
        + json.dumps(str(Path(__file__).with_suffix(".php")))
        + "; exit(1); }\n"
    )
    lab = bounds_store.lab
    with (
        patch.object(lab, "HOOK", hook + lab.HOOK),
        meter_probe.store() as (ask, ids, cli),
    ):
        ids.update(ask("tray_seed"))
        require([ids[s] for s in SKUS] == sorted({ids[s] for s in SKUS}))
        yield ask, ids, cli


def set_sale(ask, *, fee=3000, threshold=100000, unavailable=()):
    require(all(type(n) is int and 0 <= n < 10**9 for n in (fee, threshold)))
    require(
        all(s in SKUS for s in unavailable)
        and len(set(unavailable)) == len(unavailable)
    )
    require(
        ask("terms", cost=fee, threshold=threshold)
        == {"fee": fee, "minimum": threshold, "before_coupon": False}
    )
    require(ask("tray_sale", unavailable=list(unavailable)) == {"saved": 25})


def quote(ask, skus):
    require(isinstance(skus, (tuple, list)) and 1 <= len(skus) <= 25)
    require(all(s in SKUS for s in skus) and len(skus) == len(set(skus)))
    rows = ask("tray", skus=list(skus))
    require(isinstance(rows, list) and len(rows) == len(skus), "Unexpected cart batch")
    for sku, r in zip(skus, rows, strict=True):
        require(isinstance(r, list) and len(r) == 3 and r[0] == sku)
        require(
            r[1:] == [None, None]
            or (
                all(
                    isinstance(x, str) and re.fullmatch("[1-9][0-9]{0,11}", x)
                    for x in r[1:]
                )
                and int(r[2]) >= int(r[1])
            )
        )
    return rows


def capture():
    with store() as (ask, ids, cli):
        data = {"versions": ask("versions"), "cases": {}, "rejected": []}
        numbers = [ids[s] for s in SKUS]
        public = cli(numbers)
        require(all(p["prices"]["price"] == "110000" for p in public["products"]))
        set_sale(ask)
        for i, (name, skus) in enumerate(CASES.items()):
            if name == "boundary":
                set_sale(ask, fee=6000, threshold=97000, unavailable=("A3",))
            public = cli(numbers)
            if name == "changed":
                # A real edit in between publication and the cart check.
                items = [
                    {"sku": s, "price": 96000 if s == "A0" else p, "stock": s != "A3"}
                    for s, p in zip(SKUS[:5], PRICES[:5], strict=True)
                ]
                require(ask("pwindow", items=items, write=True) == {"saved": 5})
            case = {
                "fee": public["fee"],
                "threshold": public["threshold"],
                "published": [
                    p["prices"]["price"] for p in public["products"][: len(skus)]
                ],
            }
            modes = ("serial", "batch")
            for mode in modes[::-1] if i % 2 else modes:
                start = time.perf_counter_ns()
                if mode == "serial":
                    case["carts"] = [ask("rest", id=ids[sku]) for sku in skus]
                else:
                    result = ask("tray_stats", skus=skus)
                    require("rows" in result)
                    case.update(result)
                case[mode + "Us"] = (time.perf_counter_ns() - start) // 1000
            # The transport-facing role strips diagnostics.
            require(quote(ask, skus) == case["rows"])
            data["cases"][name] = case
            print(name, case["serialUs"], case["batchUs"], case["queries"], flush=True)

        def reject(name, params):
            require(ask("tray", **params) == {"rejected": True})
            data["rejected"].append(name)

        for key, params in BAD.items():
            reject(key, params)
        for key in ("formula", "coupon", "rateTax"):
            ask("terms", cost=3000, threshold=100000)
            ask("meter_probe", op=key)
            reject("policy-" + key, {"skus": ["A0"]})
        ask("terms", cost=3000, threshold=100000)
        ask("meter_probe", op="products")
        for key, sku in zip(meter_probe.PRODUCT_RISKS, SKUS[5:10], strict=True):
            reject("product-" + key, {"skus": ["A0", sku]})
        data["orders"] = ask("orders")["count"]
        return data


def check(data):
    require(
        data["versions"]["wordpress"] == "7.2"
        and data["versions"]["woocommerce"] == "11.4.1"
    )
    require(data["orders"] == 0 and tuple(data["cases"]) == tuple(CASES))
    require(
        data["rejected"]
        == [
            *BAD,
            "policy-formula",
            "policy-coupon",
            "policy-rateTax",
            *("product-" + x for x in meter_probe.PRODUCT_RISKS),
        ]
    )
    ready = missing = 0
    for name, skus in CASES.items():
        x = data["cases"][name]
        boundary = name in ("boundary", "reverseBoundary", "changed")
        fee, threshold = (6000, 97000) if boundary else (3000, 100000)
        require((x["fee"], x["threshold"]) == (fee, threshold))
        require(x["guests"] == len(skus))
        require(
            all(
                type(x[k]) is int and x[k] > 0
                for k in ("queries", "serialUs", "batchUs")
            )
        )
        require(x["published"] == list(map(str, PRICES[: len(skus)])))
        for sku, row, c in zip(skus, x["rows"], x["carts"], strict=True):
            stock = not (boundary and sku == "A3")
            p = 96000 if name == "changed" and sku == "A0" else PRICES[SKUS.index(sku)]
            shipping = 0 if p >= threshold else fee
            require(
                c
                == {
                    "status": "ready" if stock else "unavailable",
                    "sku": sku if stock else None,
                    "currency": "KRW" if stock else None,
                    "decimals": 0 if stock else None,
                    "count": int(stock),
                    "coupon_applied": False,
                    "tax": 0 if stock else None,
                    "discount": 0 if stock else None,
                    "shipping": shipping if stock else None,
                    "total": p + shipping if stock else None,
                }
            )
            if stock:
                require(row == [sku, str(c["total"] - c["shipping"]), str(c["total"])])
                ready += 1
            else:
                require(row == [sku, None, None])
                missing += 1
    return {"ready": ready, "unavailable": missing, "rejected": len(data["rejected"])}


def identity(data):
    return data | {
        "cases": {
            k: {
                field: value
                for field, value in x.items()
                if field not in ("serialUs", "batchUs", "queries")
            }
            for k, x in data["cases"].items()
        }
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", action="store_true")
    mode.add_argument("--repeat", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = capture()
        check(data)
        with OUT.open("x") as file:
            file.write(json.dumps(data, separators=(",", ":")) + "\n")
    raw = OUT.read_bytes()
    digest = sha256(raw).hexdigest()
    if not args.capture:
        require(digest == PIN)
    archived = json.loads(raw)
    print(digest, check(archived))
    if args.repeat:
        current = capture()
        require(
            check(current) == check(archived)
            and identity(current) == identity(archived)
        )


if __name__ == "__main__":
    main()
