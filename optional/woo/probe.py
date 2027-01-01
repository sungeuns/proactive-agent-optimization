"""Collect independent point-in-time WooCommerce search and exact cart observations."""

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .reader import POLLS, SKU, hint, price_of

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "results/woo-probe.json"


def seed(ask):
    items = [
        {"sku": SKU, "price": 150000},
        {"sku": "BASE", "price": 100000},
        {"sku": "DEAL", "price": 80000, "regular": 150000},
    ]
    return ask("seed", items=items, before_coupon=True)["ids"][SKU]


def guest(ask, product):
    return ask("rest", id=product, coupon="save10", postcode="04524")


def tick(t):
    time.sleep(max(0, t - time.time()))


def run():
    from .runtime import store

    with store() as ask, ThreadPoolExecutor(max_workers=8) as pool:
        product = seed(ask)
        before = price_of(guest(ask, product))
        start = int(time.time()) + 6
        end = start + 14
        plan = ask("discovery", op="schedule", first=start, end=end, price=100000)
        report = {
            "versions": ask("versions"),
            "before": before,
            "start_epoch": start,
            "duration": end - start,
            "samples": {},
            "jobs": [],
        }
        if plan != {"alarm": start, "end": end}:
            raise RuntimeError("Unexpected timer")

        def sample(phase):
            begin = int(time.time()) - start
            futures = {
                m: pool.submit(ask, "discovery", op=m) for m in (*POLLS, "storage")
            }
            q = pool.submit(guest, ask, product)
            responses = {m: v.result() for m, v in futures.items()}
            if (
                responses["markup"]["document"].split("<script")[0]
                != responses["html"]["document"]
            ):
                raise RuntimeError("Visible terms differed")
            fields = {m: hint(m, responses[m]) for m in POLLS}
            data = {
                "observed": fields,
                "guest": price_of(q.result()),
                "storage": responses["storage"],
                "begin": begin,
                "finish": int(time.time()) - start,
                "lists": {m: responses[m] for m in ("flag", "list", "filter", "max")},
            }
            report["samples"][phase] = data
            print(phase, fields, data["guest"], data["storage"], flush=True)

        def action(name):
            ask("discovery", op=name)
            report["jobs"].append(int(time.time()) - start)

        sample("planned")
        tick(start + 1)
        sample("live_before_job")
        tick(start + 6)
        action("start")
        sample("live_after_job")
        tick(end + 1)
        sample("over_before_job")
        tick(end + 6)
        action("end")
        sample("over_after_job")
        report["orders"] = ask("orders")["count"]
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    text = json.dumps(run(), sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(text, encoding="utf8")
    else:
        print(text, end="")
