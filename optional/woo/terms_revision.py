"""Test a repeated shipping revision after losing a hint or guest response."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.pack_woo import price_package

from .delta_cart import cart, observe, restore
from .prices import price, publish, require, stop
from .probe import ROOT, tick
from .reader import SKU
from .terms_signal import refresh

REPORT = ROOT / "results/woo-terms-revision.json"
LANES = ("pulse_lost", "revision_lost", "revision_blackout", "cart_lost")


class DroppedResponse(Exception):
    """Discard one completed cart read before the buyer receives its total."""


def read_lane(ask, product, folder, snapshot, prior, pulse, delivered, drop_cart):
    path = folder / "confirmed"
    seen = int(path.read_text(encoding="ascii")) if path.is_file() else None
    due = pulse or (delivered is not None and (seen is None or delivered > seen))
    mode = "fresh" if refresh("terms", 0, due) == "signal" else "changes_only"

    def channel(role, **data):
        response = ask(role, **data)
        if drop_cart and role == "rest":
            raise DroppedResponse
        return response

    try:
        result = observe(channel, product, folder, mode, snapshot, prior)
    except DroppedResponse:
        agent, _, saved = restore(folder)
        require(not agent.receipts(), "Unexpected commitment after a lost cart")
        result = {
            "cart": None,
            "decision": "dropped",
            "state": saved["state"],
            "inbox": [],
        }
    if delivered is not None and result["cart"] is not None:
        path.write_text(str(delivered), encoding="ascii")
    return {
        "pulse": pulse,
        "delivered": delivered,
        "confirmed_before": seen,
        "confirmed_after": int(path.read_text(encoding="ascii"))
        if path.is_file()
        else None,
        **result,
    }


def trial(ask, product, amount, pool, folder):
    samples = []
    catalogs = []
    revision = 1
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
        revision += int(changed)
        oracle = pool.submit(cart, ask, product)
        pending = {}
        for lane in LANES:
            # The test harness controls loss. The buyer sees neither step nor amount.
            missing = step == 22 or (lane == "revision_blackout" and 22 <= step <= 26)
            pulse = lane == "pulse_lost" and changed and not missing
            delivered = None
            if lane == "cart_lost" or (lane != "pulse_lost" and not missing):
                delivered = revision
            pending[lane] = pool.submit(
                read_lane,
                ask,
                product,
                folder / lane,
                doc,
                previous,
                pulse,
                delivered,
                lane == "cart_lost" and step == 22,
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
                "revision": revision,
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
            "post_enrollment_confirmed": sum(
                row["cart"] is not None for row in records[1:]
            ),
            "dropped_responses": sum(
                row["decision"] == "dropped" for row in records[1:]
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
    with store(prices=True) as ask, ThreadPoolExecutor(5) as pool:
        items = [{"sku": f"OW-{i}", "price": 120000 + i} for i in range(99)] + [
            {"sku": SKU, "price": 150000}
        ]
        product = ask("seed", items=items, before_coupon=False)["ids"][SKU]
        price(ask, "activate")
        token = publish(ask, [item["sku"] for item in items])
        trials = []
        for amount in (100000, 99999):
            with TemporaryDirectory(prefix="ow-revision-") as folder:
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
