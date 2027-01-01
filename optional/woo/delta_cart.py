"""Test the cost of suppressing a checkout refresh when no product rows change."""

import argparse
import hashlib
import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.core import Agent
from pao.demo import offer
from tools.pack_woo import price_package
from tools.woo_list import review

from .buyer import now, setup
from .prices import price, publish, require, stop
from .probe import ROOT, guest, tick
from .reader import CEILING, COUPON, SKU, price_of
from .watch import watch

REPORT = ROOT / "results/woo-delta-cart.json"
LANES = ("fresh", "changes_only")
PHASES = ("baseline", "drop", "terms", "repeat", "end")


def ms():
    return time.time_ns() // 1_000_000


def cart(ask, product):
    start = ms()
    quote = guest(ask, product)
    finish = ms()
    require(price_of(quote) is not None and quote["tax"] == 0, "Invalid guest quote")
    return {"from_ms": start, "to_ms": finish} | {
        key: quote[key] for key in ("total", "shipping", "discount", "tax")
    }


def restore(folder):
    sid = (folder / "id").read_text(encoding="ascii")
    agent = Agent(folder / "watch.db", now)
    saved = agent.watch(sid)
    require(
        saved["sku"] == SKU
        and saved["state"] in ("active", "complete")
        and saved["ceiling"] == CEILING
        and saved["expires"] > now(),
        "Invalid watch",
    )
    return agent, sid, saved


def observe(ask, product, folder, lane, snapshot, previous):
    """Restart the agent from disk for each decision. Never give it the reference cart."""
    quote = None
    decision = "skip"
    if previous is None:
        folder.mkdir()
        quote = cart(ask, product)
        setup(folder, quote["total"])
        decision = "enroll"
    else:
        agent, sid, saved = restore(folder)
        rule = watch(product, saved["sku"], saved["ceiling"], COUPON)
        targets = review(snapshot, [rule], "lab-kr", now(), 30)["confirm_cart"]
        changed = previous["items"] != snapshot["items"]
        if (
            saved["state"] == "active"
            and product in targets
            and (lane == "fresh" or changed)
        ):
            quote = cart(ask, product)
            version = saved["version"] + 1
            until = min(quote["from_ms"] // 1000 + 3, snapshot["until"])
            current = offer(version, total=quote["total"], sku=SKU, until=until)
            require(now() < until, "Guest quote expired during the lab check")
            decision = agent.decide(sid, current, version, str(version))
    agent, _, state = restore(folder)
    receipts = agent.receipts()
    require(len(receipts) <= 1, "Duplicate commitment")
    return {
        "cart": quote,
        "decision": decision,
        "state": state["state"],
        "inbox": [
            {k: r[k] for k in ("sku", "total", "received", "version")} for r in receipts
        ],
    }


def trial(ask, product, folder, amount, previous):
    phases = []
    for phase in PHASES:
        if phase in ("baseline", "terms"):
            terms = ask("terms", before_coupon=phase == "terms")
            require(
                terms
                == {"before_coupon": phase == "terms", "minimum": 100000, "fee": 15000},
                "Unexpected shipping rule",
            )
        if phase in ("drop", "end"):
            ask("update", id=product, price=amount if phase == "drop" else 150000)
        if previous:
            tick(previous["observed"] + 1)
        reply = price(ask, "read")
        require(reply["status"] == 200, "Missing guest catalog")
        snapshot = reply["data"]
        current = 150000 if phase in ("baseline", "end") else amount
        require(
            len(snapshot["items"]) == 100
            and snapshot["items"][-1] == [product, SKU, current, 1]
            and (not previous or snapshot["observed"] > previous["observed"]),
            "Unexpected product list",
        )
        if phase in ("terms", "repeat"):
            require(
                previous["items"] == snapshot["items"], "Catalog changed with shipping"
            )
        reference = cart(ask, product)
        shipping = (
            15000 if current - (0 if terms["before_coupon"] else COUPON) < 100000 else 0
        )
        require(
            reference["total"] == current + shipping - COUPON
            and reference["shipping"] == shipping,
            "Unexpected checkout total",
        )
        lanes = {}
        for lane in LANES:
            result = observe(
                ask,
                product,
                folder / lane,
                lane,
                snapshot,
                None if phase == "baseline" else previous,
            )
            if result["cart"]:
                require(
                    result["cart"]["total"] == reference["total"], "Inconsistent carts"
                )
            committed = (
                lane == "fresh"
                and amount == 100000
                and phase in ("terms", "repeat", "end")
            )
            require(len(result["inbox"]) == int(committed), "Unexpected agent receipt")
            lanes[lane] = result
        phases.append(
            {
                "phase": phase,
                "snapshot": snapshot,
                "before_coupon": terms["before_coupon"],
                "oracle": reference,
                "lanes": lanes,
            }
        )
        previous = snapshot
    return {
        "name": "shipping" if amount == 100000 else "below_minimum",
        "phases": phases,
        "post_enrollment_carts": {
            lane: sum(p["lanes"][lane]["cart"] is not None for p in phases[1:])
            for lane in LANES
        },
    }


def run():
    from .runtime import store

    release = price_package()
    with store(prices=True) as ask:
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(99)] + [
            {"sku": SKU, "price": 150000}
        ]
        product = ask("seed", items=items, before_coupon=False)["ids"][SKU]
        price(ask, "activate")
        token = publish(ask, [item["sku"] for item in items])
        previous = None
        trials = []
        for amount in (100000, 99999):
            with TemporaryDirectory(prefix="ow-delta-") as folder:
                case = trial(ask, product, Path(folder), amount, previous)
            trials.append(case)
            previous = case["phases"][-1]["snapshot"]
        stop(ask, token)
        orders = ask("orders")["count"]
        require(
            orders == 0 and release == price_package(), "Unexpected order or ZIP change"
        )
        return {
            "plugin_sha256": hashlib.sha256(release).hexdigest(),
            "versions": ask("versions"),
            "orders": orders,
            "trials": trials,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = run()
    if args.save:
        REPORT.write_text(
            json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf8",
        )
    for row in result["trials"]:
        print(
            row["name"],
            [p["oracle"]["total"] for p in row["phases"]],
            row["post_enrollment_carts"],
        )
