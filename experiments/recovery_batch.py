"""Compare authorized reconnect checks for distinct products on loopback HTTP."""

import argparse
import json
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from pao.demo import offer
from pao.http import Lab

from .reconnect import reconcile

START = 1800000000
REPORT = Path(__file__).resolve().parents[1] / "results" / "recovery-batch.json"


def measure(count, shared):
    now = START
    with TemporaryDirectory() as folder:
        grants = set()
        expected = {}
        with Lab(folder, lambda: now, auto=False) as host:
            for i in range(count):
                sku = str(i).zfill(64)
                host.publish(offer(1, sku=sku, until=START + 7200))
                sid = host.watch(sku, approved=True)
                grants.add(sid)
                if shared:
                    host.agent.approve_recovery(sid, approved=True)
                host.publish(offer(2, 690000, sku=sku, until=START + 7200))
                if i % 3 == 1:
                    host.publish(offer(3, 710000, sku=sku, until=START + 7200))
                elif i % 3 == 2:
                    host.publish(
                        offer(3, 680000, sku=sku, stock=False, until=START + 7200)
                    )
                else:
                    expected[sid] = (sku, 690000, 2)
            setup = host.counts["offer_reads"]
        # All changes predate the hint lifetime when the host returns.
        now += 600
        with Lab(folder, lambda: now, auto=False) as host:
            host.flush()
            if host.agent.receipts() or host.counts["attempts"]:
                raise RuntimeError("Unexpected receipt from expired callback")
            if shared:
                result = host.recover()
                if result["failed"] or result["more"] or host.recover()["claimed"]:
                    raise RuntimeError("Unexpected recovery state")
                requests = host.counts["recovery_requests"]
            else:
                counters = Counter()
                reconcile(host, grants, counters)
                requests = host.counts["offer_reads"]
                if requests != counters["extra_reads"]:
                    raise RuntimeError("Expected one individual request per approval")
            rows = host.agent.receipts()
            observed = {r["sub"]: (r["sku"], r["total"], r["version"]) for r in rows}
            if observed != expected or len(rows) != len(expected):
                raise RuntimeError("Receipt mismatch after recovery")
            return {
                "setup_reads": setup,
                "recovery_http": requests,
                "sku_reads": host.counts["offer_reads"],
                "receipts": len(rows),
            }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    panels = {}
    for n in (1, 10, 100):
        individual, batch = measure(n, False), measure(n, True)
        panels[n] = {"individual": individual, "batch": batch}
        print(
            n,
            "distinct SKUs,",
            individual["recovery_http"],
            "→",
            batch["recovery_http"],
            "reconnect requests,",
            batch["receipts"],
            "matched local receipts per arm",
        )
    report = {
        "synthetic": True,
        "loopback": True,
        "offline_seconds": 600,
        "panels": panels,
    }
    data = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    if args.check:
        if data != REPORT.read_bytes():
            raise SystemExit("Recovery batch changed")
    else:
        REPORT.write_bytes(data)


if __name__ == "__main__":
    main()
