"""Compare a global shipping settings hint and periodic cart checks in a local lab."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.pack_woo import price_package

from .delta_cart import cart, observe
from .prices import price, publish, require, stop
from .probe import ROOT, tick
from .reader import SKU

REPORT = ROOT / "results/woo-terms-signal.json"
LANES = ("always", "item_only", "terms", "lost", "terms_periodic", "lost_periodic")


def refresh(lane, step, signal):
    """Return a reason to revisit an unchanged candidate. No access to totals or events."""
    if lane == "always":
        return "always"
    if signal and lane in ("terms", "lost", "terms_periodic", "lost_periodic"):
        return "signal"
    if lane in ("terms_periodic", "lost_periodic") and step % 4 == 0:
        return "periodic"
    return "item_only"


def read_lane(ask, product, folder, lane, step, signal, snapshot, prior):
    reason = refresh(lane, step, signal)
    mode = "changes_only" if reason == "item_only" else "fresh"
    actual = observe(ask, product, folder, mode, snapshot, prior)
    return {"signal": signal, "reason": reason, **actual}


def trial(ask, product, amount, pool, folder):
    samples = []
    catalogs = []
    previous = rule = None
    for step in range(28):
        if step in (0, 22):
            ask("terms", before_coupon=step == 22)
        if step in (1, 27):
            ask("update", id=product, price=amount if step == 1 else 150000)
        if previous:
            tick(previous["observed"] + 1)
        # The signal is derived from a separate read of saved settings.
        # The result of the fixture write is never used to decide which buyers run.
        settings = pool.submit(ask, "terms_signal")
        reply = price(ask, "read")
        require(reply["status"] == 200, "Missing catalog")
        doc = reply["data"]
        rows = doc["items"]
        require(
            len(rows) == 100 and rows[-1][:2] == [product, SKU],
            "Unexpected public scope",
        )
        current = settings.result()
        changed = rule is not None and current != rule
        oracle = pool.submit(cart, ask, product)
        pending = {}
        for lane in LANES:
            delivered = changed and lane in ("terms", "terms_periodic")
            pending[lane] = pool.submit(
                read_lane,
                ask,
                product,
                folder / lane,
                lane,
                step,
                delivered,
                doc,
                previous,
            )
        lanes = {lane: f.result() for lane, f in pending.items()}
        reference = oracle.result()
        for outcome in lanes.values():
            if outcome["cart"]:
                require(
                    outcome["cart"]["total"] == reference["total"],
                    "Guest cart disagreement",
                )
        if rows not in catalogs:
            catalogs.append(rows)
        samples.append(
            {
                "step": step,
                "observed": doc["observed"],
                "until": doc["until"],
                "catalog": catalogs.index(rows),
                "settings": current,
                "changed": changed,
                "oracle": reference,
                "lanes": lanes,
            }
        )
        previous, rule = doc, current
    summary = {}
    for lane in LANES:
        records = [s["lanes"][lane] for s in samples]
        commits = [i for i, row in enumerate(records) if row["decision"] == "recorded"]
        require(len(commits) <= 1, "Duplicate inbox entry")
        summary[lane] = {
            "post_enrollment_carts": sum(
                row["cart"] is not None for row in records[1:]
            ),
            "recorded_step": commits[0] if commits else None,
        }
    return {
        "amount": amount,
        "catalogs": catalogs,
        "samples": samples,
        "summary": summary,
    }


def run():
    from .runtime import store

    release = price_package()
    with store(prices=True) as ask, ThreadPoolExecutor(7) as pool:
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(99)] + [
            {"sku": SKU, "price": 150000}
        ]
        product = ask("seed", items=items, before_coupon=False)["ids"][SKU]
        price(ask, "activate")
        token = publish(ask, [item["sku"] for item in items])
        trials = []
        for amount in (100000, 99999):
            with TemporaryDirectory(prefix="ow-terms-") as folder:
                case = trial(ask, product, amount, pool, Path(folder))
            print(amount, case["summary"], flush=True)
            trials.append(case)
        stop(ask, token)
        orders = ask("orders")["count"]
        require(
            orders == 0 and release == price_package(),
            "Unexpected order or installer change",
        )
        return {
            "orders": orders,
            "trials": trials,
            "versions": ask("versions"),
            "plugin_sha256": hashlib.sha256(release).hexdigest(),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = run()
    if args.save:
        REPORT.write_text(
            json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
