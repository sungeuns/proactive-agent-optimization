"""Run a real local webhook lifecycle without contacting a third party."""

import json
import time
from tempfile import TemporaryDirectory

from .http import Lab


def offer(version, total=1000000, *, sku="Q", stock=True, currency="KRW", until=None):
    return {
        "merchant": "demo",
        "sku": sku,
        "version": version,
        "currency": currency,
        "total": total,
        "stock": stock,
        "valid_until": int(time.time()) + 3600 if until is None else until,
    }


def run(folder):
    with Lab(folder) as lab:
        if "events" not in lab.rpc("initialize")["capabilities"]:
            raise RuntimeError("missing event capability")
        event = lab.rpc("events/list")["events"][0]
        lab.publish(offer(1))
        sid = lab.watch(approved=True)
        cancelled = lab.watch(approved=True)
        lab.revoke(cancelled)
        before = lab.counts["offer_reads"]
        time.sleep(0.1)
        idle = lab.counts["offer_reads"] - before
        queued = lab.publish(offer(2, 700000))
        deadline = time.monotonic() + 5
        while not lab.agent.receipts() and time.monotonic() < deadline:
            time.sleep(0.01)  # Test observer reads local evidence only.
        # No manual flush. A receipt here proves the background worker woke up.
        rows = lab.agent.receipts()
        if (
            idle
            or queued != 1
            or len(rows) != 1
            or rows[0]["sub"] != sid
            or lab.counts["offer_reads"] - before != 1
            or lab.counts["attempts"] != 1
        ):
            raise RuntimeError("unexpected delivery outcome")
        return {
            "environment": "loopback HTTP, synthetic offer, local inbox",
            "event": event["name"],
            "verified_callbacks": lab.counts["verified"],
            "idle_offer_reads": idle,
            "verification_reads_after_change": lab.counts["offer_reads"] - before,
            "delivery_attempts": lab.counts["attempts"],
            "active_receipts": len(rows),
            "revoked_receipts": sum(r["sub"] == cancelled for r in rows),
            "variant": rows[0]["sku"],
            "delivered_total_krw": rows[0]["total"],
        }


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        print(json.dumps(run(folder), indent=2))
