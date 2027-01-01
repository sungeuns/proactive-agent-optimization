"""Measure merchant HTTP work for individual and shared public quote watches."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pao.core import Grant
from pao.demo import offer
from pao.http import Lab

START = 1800000000
REPORT = Path(__file__).resolve().parents[1] / "results" / "fanout.json"
PANELS = {
    "one": [1],
    "ten": [10],
    "hundred": [100],
    "ten_skus": [10] * 10,
    "skew": [60, 20, 10, 5, 5],
    "distinct": [1] * 100,
}
# The first three updates cannot qualify. The final two test partial completion.
PRICES = (980000, 930000, 810000, 700000, 650000)


def run(sizes, grouped):
    now = START
    groups = {}
    for i, size in enumerate(sizes):
        groups[f"Q{i}"] = [700000 if j % 2 == 0 else 650000 for j in range(size)]
    with TemporaryDirectory() as folder, Lab(folder, lambda: now, auto=False) as lab:
        watches = {}
        expected = {}
        for sku, ceilings in groups.items():
            lab.publish(offer(1, sku=sku, until=START + 600))
            if grouped:
                ids = lab.watch_group(sku, [Grant(c, True) for c in ceilings])
            else:
                ids = [lab.watch(sku, approved=True, ceiling=c) for c in ceilings]
            for index, (member, ceiling) in enumerate(zip(ids, ceilings)):
                watches[member] = (sku, index)
                # Independently authored first-match labels for the fixed price schedule.
                version = 5 if ceiling == 700000 else 6
                expected[(sku, index)] = (
                    sku,
                    version,
                    ceiling,
                    START + version,
                    "price",
                )
        setup = lab.counts["offer_reads"]
        for version, total in enumerate(PRICES, 2):
            now = START + version
            for sku in groups:
                lab.publish(offer(version, total, sku=sku, until=START + 600))
            lab.flush()
        receipts = lab.agent.receipts()
        observed = {
            watches[r["sub"]]: (
                r["sku"],
                r["version"],
                r["total"],
                r["received"],
                r["kind"],
            )
            for r in receipts
        }
        if len(receipts) != len(expected) or observed != expected:
            raise RuntimeError("Member outcomes differ from the independent schedule")
        return {
            "setup_reads": setup,
            "verification_callbacks": lab.counts["verified"],
            "change_callbacks": lab.counts["attempts"],
            "change_reads": lab.counts["offer_reads"] - setup,
            "local_receipts": len(receipts),
        }


def measure(sizes):
    individual = run(sizes, False)
    shared = run(sizes, True)
    return {
        "watches": sum(sizes),
        "skus": len(sizes),
        "individual": individual,
        "shared": shared,
        "change_read_factor": round(
            individual["change_reads"] / shared["change_reads"], 3
        ),
        "callback_factor": round(
            individual["change_callbacks"] / shared["change_callbacks"], 3
        ),
    }


def first_failure(size, duration):
    """Drop one POST at the start of a sale. The retry is due a second later."""
    now = START
    with TemporaryDirectory() as folder, Lab(folder, lambda: now, auto=False) as lab:
        lab.publish(offer(1, until=START + 600))
        for _ in range(100 // size):
            if size == 1:
                lab.watch(approved=True)
            else:
                lab.watch_group("Q", [Grant(700000, True)] * size)
        send = lab.post_hint
        dropped = False

        def lose_once(body, headers):
            nonlocal dropped
            if not dropped:
                dropped = True
                raise ConnectionError("one lost request")
            return send(body, headers)

        lab.publish(offer(2, 700000, until=now + duration))
        with patch.object(lab, "post_hint", side_effect=lose_once):
            lab.flush()
        initial = len(lab.agent.receipts())
        now += 1
        lab.flush()
        receipts = lab.agent.receipts()
        if initial != 100 - size or len(receipts) != (100 if duration > 1 else initial):
            raise RuntimeError("Unexpected recovery across the deadline")
        if any(
            r["received"] >= START + duration or r["version"] != 2 for r in receipts
        ):
            raise RuntimeError("Receipt outside sale")
        return {
            "group_size": size,
            "duration": duration,
            "initial": initial,
            "recovered": len(receipts) - initial,
            "missed": 100 - len(receipts),
            "attempts": lab.counts["attempts"],
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = {"loopback": True, "synthetic": True, "prices": PRICES, "panels": {}}
    for name, sizes in PANELS.items():
        panel = result["panels"][name] = measure(sizes)
        print(
            name,
            panel["individual"]["change_reads"],
            "→",
            panel["shared"]["change_reads"],
            "change reads,",
            panel["watches"],
            "matched local receipts per arm",
            flush=True,
        )
    result["one_lost_post"] = [
        first_failure(size, duration) for duration in (1, 2) for size in (1, 10, 100)
    ]
    data = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()
    if args.check:
        if REPORT.read_bytes() != data:
            raise SystemExit("Shared-subscription results changed")
    else:
        REPORT.write_bytes(data)


if __name__ == "__main__":
    main()
