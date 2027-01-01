"""Timed comparison of a single watched item in eight isolated synthetic readers."""

import argparse
import hashlib
import json
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import woo_list, woo_watch
from tools.pack_woo import price_package

from .blind import ms, truth
from .fresh import BUYER, cart, follow, jobs
from .fresh_buyer import KEYS, resume
from .fresh_origin import process
from .prices import price, publish, require, sweep
from .probe import ROOT, tick
from .reader import CEILING, COUPON, SKU, page
from .screen import Session
from .watch import watch

REPORT = ROOT / "results/woo-price-trial.json"
READERS = ("native4096", "prices4096", "prices_text4096", "prices20000")
ARMS = ("html", "markup", "native", "prices", *READERS)
TICKS = (0, 11, 16, 27)


def read_prices(docs, product):
    # The buyer knows the item's ID and SKU before any campaign is selected.
    w = watch(product, SKU, CEILING, COUPON)
    result = {}
    for key, arm in zip(KEYS, ARMS, strict=True):
        data = docs[key]
        if data is None:
            result[key] = None
        elif arm in ("html", "markup"):
            result[key] = page(data, arm == "markup")
        elif arm.startswith("native"):
            require(
                len(data) == 100 and len({row["id"] for row in data}) == 100,
                "Incomplete native batch",
            )
            (row,) = [r for r in data if r["id"] == product]
            quote = woo_watch.public_price(row, SKU)
            result[key] = quote[0] if quote and quote[1] else None
        else:
            result[key] = None
            try:
                chosen = woo_list.review(data, [w], "lab-kr", int(time.time()), 30)
            except woo_list.Invalid:
                continue
            if len(data["items"]) == 100 and (
                chosen["above"] or chosen["confirm_cart"]
            ):
                result[key] = woo_list.unpack(data)[product][1]
    return result


def capture(ask, pool, ids):
    start = ms()
    visible = pool.submit(ask, "discovery", op="snapshot")
    raw = pool.submit(price, ask, "native", ids=ids)
    listed = pool.submit(price, ask, "read", plain=True)
    public = visible.result()
    native = raw.result()["data"]
    doc = listed.result()["data"]
    built = ms()
    require(
        len(native) == 100 and doc["items"][-1][1] == SKU,
        "Missing target at end of list",
    )
    require(
        doc == woo_list.build([native], "lab-kr", doc["observed"], doc["until"]),
        "Paired price rows disagree",
    )
    output = sweep({"once": True, "native": native, "prices": doc})
    actual = output["limits"]
    docs = [public["html"], public["markup"], native, doc]
    for name in READERS:
        record = actual[name]
        value = record.pop("value")
        require(
            (value is None) == record["truncated"] and record["requests"] == 1,
            "Invalid reader result",
        )
        docs.append(value)
    brief = {
        "from": start,
        "built": built,
        "to": ms(),
        "until": doc["until"],
        "observed": doc["observed"],
        "readers": actual,
        "version": output["openclaw"],
        "target": doc["items"][-1],
        "rows": len(native),
    }
    return brief, dict(zip(KEYS, docs, strict=True))


def trial(case):
    from .runtime import store

    with (
        store(prices=True) as ask,
        TemporaryDirectory(prefix="ow-price-") as folder,
        ExitStack() as stack,
        ThreadPoolExecutor(max_workers=11) as pool,
    ):
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(99)] + [
            {"sku": SKU, "price": 150000}
        ]
        ids = ask("seed", items=items, before_coupon=True)["ids"]
        product = ids[SKU]
        price(ask, "activate")
        publish(ask, [p["sku"] for p in items])
        screens = Session(stack)
        _, initial = cart(ask, product)
        subprocess.run(
            [*BUYER, folder, str(initial[2])], cwd=ROOT, check=True, timeout=15
        )
        enrolled = ms()
        buyer = stack.enter_context(
            process(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "optional.woo.price_trial",
                    "--buyer",
                    folder,
                    "--product",
                    str(product),
                ]
            )
        )
        require(
            json.loads(buyer.stdout.readline()) == {"ready": True}, "Buyer not ready"
        )
        ready = ms()
        origin = ready // 1000 + 4
        first = origin + 6 + secrets.randbelow(2)
        end = first + 14
        amount = 99999 if case == "shipping" else 100000
        selected = ms()
        plan = ask("discovery", op="schedule", first=first, end=end, price=amount)
        require(plan == {"alarm": first, "end": end}, "Unexpected sale window")
        saved = ms()
        screens.start(origin, KEYS, coverage_ms=32000)
        actions = pool.submit(jobs, ask, first, end, case == "delayed")
        audits = pool.submit(truth, ask, product, plan, origin * 1000)
        rows = []
        for offset in TICKS:
            tick(origin + offset + 0.1)
            row, docs = capture(ask, pool, [ids[p["sku"]] for p in items])
            follow(row, docs, buyer, pool, ask, product, screens)
            rows.append(row)
            print(
                case,
                offset,
                row["to"] - row["from"],
                row["prices"],
                list(row["receipts"]),
                flush=True,
            )
        tick(origin + 32.5)
        audit = audits.result()
        traces = screens.finish(
            start=(first - origin) * 1000,
            end=(end - origin) * 1000,
            eligible=audit["live"]["total"] <= CEILING,
        )
        return {
            "case": case,
            "versions": ask("versions"),
            "initial": initial,
            "enrolled": enrolled,
            "ready": ready,
            "selected": selected,
            "saved": saved,
            "origin": origin,
            "first": first,
            "end": end,
            "audit": audit,
            "actions": actions.result(),
            "rows": rows,
            "screens": traces,
            "orders": ask("orders")["count"],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--buyer", type=Path)
    parser.add_argument("--product", type=int)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.buyer:
        resume(args.buyer, lambda docs: read_prices(docs, args.product))
    else:
        release = price_package()
        trials = []
        for case in ("prompt", "delayed", "shipping"):
            report = trial(case)
            print(
                case,
                {k: v["score"]["outcome"] for k, v in report["screens"].items()},
                flush=True,
            )
            trials.append(report)
        require(price_package() == release, "Plugin changed during run")
        if args.save:
            out = {
                "plugin_sha256": hashlib.sha256(release).hexdigest(),
                "arms": dict(zip(KEYS, ARMS, strict=True)),
                "trials": trials,
            }
            REPORT.write_text(
                json.dumps(out, sort_keys=True, separators=(",", ":")) + "\n",
                encoding="utf8",
            )
