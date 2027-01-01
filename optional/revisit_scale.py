"""Replay measured Woo rows under synthetic clocks through the actual private watcher."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from tools import revisit
from tools.lead_reader import require

from . import revisit_woo as woo

REPORT = woo.REPORT.with_name("revisit-scale.json")
SITE = "https://offerwatch.invalid"
MODES = (
    "direct",
    "minute_direct",
    "page",
    "cache60",
    "frozen",
    "expired",
    "lost_shipping",
    "bad_receipt",
)
RATES = (1, 5, 15, 60)


def pack(obj):
    return json.dumps(obj, separators=(",", ":")).encode()


def case(data, mode, rate, twice=True):
    require(mode in MODES and rate in RATES)
    phases = data["phases"]
    start = phases["before"]["copy"]["at"]
    rows = phases["before"]["copy"]["items"]
    grant = {
        "origin": SITE,
        "until": start + 900,
        "watch": [[int(k), v["sku"], woo.LIMIT] for k, v in rows.items()],
    }
    now = start * 1000
    direct = mode in ("direct", "minute_direct")
    pages, carts, rejected = [0] * 7, [0] * 7, [0] * 7
    batches, failed, cache_hits, initial = 0, 0, 0, 0
    expected, alerts = [], []
    previous = {}
    counts = dict.fromkeys(woo.IDS, 0)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve() / "watch"

        def run(action, raw=b"", **kwargs):
            return revisit.run(folder, action, raw, clock=lambda: now, **kwargs)

        run("start", pack(grant), direct=direct, twice=twice)
        for i, phase in enumerate(woo.PHASES):
            at = start + i * 60
            record = phases[phase]
            real = {k: v["row"] for k, v in record["checks"].items()}
            for k, row in real.items():
                if (
                    previous.get(k, 0) > woo.LIMIT >= row["total"]
                    and counts[k] < 1 + twice
                ):
                    counts[k] += 1
                    expected.append([phase, int(k), row["total"]])
                previous[k] = row["total"]
            if phase != "fee" and (mode != "frozen" or not i):
                public = woo.catalog(phase, record["copy"])
                issued = at - 900 if mode == "expired" and i else at
                page = pack(
                    {
                        "format": "offerwatch-kr-1",
                        "origin": SITE,
                        "read": issued,
                        "rows": [
                            [int(k), v["sku"], v["unit"], v["shipping"], issued + 900]
                            for k, v in public.items()
                        ],
                    }
                )
            for j in range(rate):
                if mode == "minute_direct" and j:
                    continue
                now = 1000 * at + 10 + j * (60000 // rate)
                if (
                    not direct
                    and (mode != "frozen" or not i)
                    and (not j or mode not in ("cache60", "frozen"))
                ):
                    pages[i] += 1
                elif not direct:
                    cache_hits += 1
                if mode == "lost_shipping" and phase == "shipping":
                    failed += 1
                    continue
                try:
                    batch = run("plan", b"" if direct else page, direct=direct)
                except ValueError:
                    if mode != "expired" or not i:
                        raise
                    rejected[i] += 1
                    continue
                if not batch["items"]:
                    continue
                batches += 1
                if i == 0 and j == 0:
                    initial = len(batch["items"])
                now += 200
                receipt = {k: batch[k] for k in ("token", "context", "origin")}
                quotes = receipt["quotes"] = []
                for pid, sku in batch["items"]:
                    row = real[str(pid)]
                    require(sku == row["sku"])
                    quotes.append(
                        [
                            pid,
                            sku,
                            now,
                            row["unit"],
                            row["shipping"],
                            row["fee"],
                            row["total"],
                        ]
                    )
                carts[i] += len(quotes)
                bad = mode == "bad_receipt" and phase == "shipping" and not j
                if bad:
                    quotes[0][-1] += 1
                now += 1
                try:
                    response = run("confirm", pack(receipt))
                except ValueError:
                    if not bad:
                        raise
                    rejected[i] += 1
                    continue
                require(not bad)
                for a in response["alerts"]:
                    item = [phase, a["id"], a["total"]]
                    require(item in expected and item not in alerts)
                    alerts.append(item)
        run("stop")
    c, p = sum(carts), sum(pages)
    return {
        "mode": mode,
        "visits_per_minute": rate,
        "cap": 1 + twice,
        "opportunities": len(expected),
        "alerts": alerts,
        "missed": [x for x in expected if x not in alerts],
        "pages": pages,
        "carts": carts,
        "rejected": rejected,
        "initial_carts": initial,
        "total_carts": c,
        "failed_page_attempts": failed,
        "cache_hits": cache_hits,
        "quote_batches": batches,
        "bulk_provider_requests": p + batches,
        "total_pages": p,
        "provider_requests": p + c,
        "store_requests": p + 3 * c,
        "store_requests_per_hit": round((p + 3 * c) / len(alerts), 3)
        if alerts
        else None,
        "carts_per_hit": round(c / len(alerts), 3) if alerts else None,
    }


def replay():
    source = woo.REPORT.read_bytes()
    data = json.loads(source)
    woo.grade(data)
    return {
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "clock": "synthetic 60s per phase, 200ms batch",
        "phases": list(woo.PHASES),
        "cases": [
            case(data, m, n, t)
            for t in (True, False)
            for n in (RATES if t else (60,))
            for m in (MODES if t else MODES[:4])
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = replay()
    if args.write:
        REPORT.write_text(json.dumps(result, indent=1) + "\n")
    require(result == json.loads(REPORT.read_bytes()))
    for c in result["cases"]:
        print(
            c["mode"],
            c["visits_per_minute"],
            c["cap"],
            len(c["alerts"]),
            c["total_pages"],
            c["total_carts"],
            c["store_requests"],
        )
