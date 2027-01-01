"""Separate late-display stress test on eight isolated, calibrated displays."""

import argparse
import json
from contextlib import ExitStack

from .blind import ms
from .fresh_buyer import KEYS
from .probe import ROOT, tick
from .screen import Session
from .zone_text import lifetime

REPORT = ROOT / "results/woo-zone-deadline.json"
LEADS = (1100, 650, 475, 50)


def run():
    # Each adjacent pair receives a synthetic pre-confirmed fact. Swap the order
    # every block. No WooCommerce lookup, approval or real user in this timing test.
    results = []
    with ExitStack() as stack:
        screens = Session(stack)
        for repeat in range(4):
            origin = ms() // 1000 + 1
            end = origin * 1000 + 2200
            screens.start(origin, KEYS, coverage_ms=3200)
            records = {}
            for i, key in enumerate(KEYS):
                lead = LEADS[i // 2]
                bounded = (i + repeat) % 2 == 1
                tick((end - lead) / 1000)
                now = ms()
                timeout = lifetime(now, end) if bounded else 750
                records[key] = {
                    "lead": lead,
                    "actual": end - now,
                    "bounded": bounded,
                    "timeout": timeout,
                }
                if timeout is not None:
                    screens.sent[key] = now - screens.origin
                    screens.screens[i].send("woo_exact", timeout=timeout)
            tick(origin + 3.6)
            traces = screens.finish(start=0, end=2200, eligible=True)
            results.append({"arms": records, "screens": traces})
            print(
                [(r["score"]["outcome"], r["score"]["flags"]) for r in traces.values()],
                flush=True,
            )
    return results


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
