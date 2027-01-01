"""Use only prior list lengths. Exercise real exports and ZIP scans on invented SKUs."""

import json
import subprocess
import sys
import tempfile
from collections import Counter
from itertools import pairwise
from pathlib import Path

from tools import lantern_latch_snapshot as device

from . import bouquet_interest as interest
from . import lantern_folio_scale as folio
from . import lantern_latch_kit as kit

need = device.f.need
OUT = kit.ROOT / "results/lantern-latch-feed-scale.json"
WEB_PIN = "b0f0806bfda5b4269e6aef639eeee479d81907b1dc49f7213e5c08cb25212a8b"
LIMIT = 2000
# Delivered prices relative to a synthetic private budget, in order of observation.
PATHS = ((1, 0, 2, -1), (1, 0, 0, 0), (0, 1, -1, -1), (1, -1, 0, 1), (-1, -1, 0, 0))
NODE = """
const feed = require('./tools/lantern_latch_feed.js');
const {tables, watches, sizes} = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
for (const n of sizes) {
  const files = tables.map(t => t.slice(0, n+1).join('\\n'));
  const rows = feed.compare(files, 100000, 'ScaleTrial').reverse();
  const catalog = feed.catalog(rows);
  const lists = {};
  for (const k of new Set([1, Math.min(5, n), n])) {
    lists[k] = feed.watches(rows, watches.slice(0, k).reverse().join('\\n'));
  }
  process.stdout.write(JSON.stringify({catalog, lists}) + '\\n');
}
"""


def distribution(hist):
    need(hist and 1 <= min(hist) <= max(hist) <= LIMIT)
    summary = interest.histogram(hist)
    return {
        "sizes": [min(hist), summary["p50"], summary["p95"], summary["p99"], max(hist)],
        **{k: summary[k] for k in ("lists", "items", "single", "ge10", "ge100")},
    }


def sources():
    """One observed branch-edition or one inferred nonempty account-period list."""
    stores = {}
    for name, source in folio.verify()["source"].items():
        hist = Counter(row[0] for day in source["days"] for row in day["counts"])
        stores[name] = distribution(hist)
    need(folio.digest(interest.WEB) == WEB_PIN)
    web = json.loads(interest.WEB.read_bytes())
    interest.validate(web)
    lists = {}
    for name, months in (
        ("cosmetics", interest.MONTHS),
        ("electronics", ["electronics"]),
    ):
        for kind in ("repeat", "cart"):
            hist = Counter()
            for month in months:
                hist.update(interest.sizes(web[month]["groups"][kind]["sizes"]))
            lists[name + "_" + kind] = distribution(hist)
    return stores, lists


def example(i):
    cap = 100000 + i % 3
    return f"S{i:04d}", cap, [cap + d for d in PATHS[i % len(PATHS)]]


def exports(sizes):
    tables = [["id\tprice\tavailability\tshipping(country:price)"] for _ in range(4)]
    watches = []
    for i in range(max(sizes)):
        sku, cap, totals = example(i)
        watches.append(f"{sku} {cap}")
        for table, total in zip(tables, totals, strict=True):
            table.append(f"{sku}\t{total - 3000} KRW\tin_stock\tKR:3000 KRW")
    data = json.dumps({"tables": tables, "watches": watches, "sizes": sizes})
    output = subprocess.run(
        ["node", "-e", NODE],
        cwd=kit.ROOT,
        input=data.encode(),
        capture_output=True,
        check=True,
        timeout=30,
    )
    for n, line in zip(sizes, output.stdout.splitlines(), strict=True):
        yield n, json.loads(line)


def individual(catalog, private):
    """Check each local watch in isolation against its public line and price path."""
    watches = [device.f.parse(line) for line in private.splitlines()]
    result = []
    for i, watch in enumerate(reversed(watches)):
        sku, cap, path = example(i)
        need(watch["sku"] == sku and watch["cap"] == cap)
        doc = device.resume.read(catalog[i])
        peaks = [[n, p] for n, p in enumerate(path, 1) if p > max(path[n:], default=0)]
        need(doc["peaks"] == [["00000", "99999", peaks]])
        origin = None
        for n, (before, after) in enumerate(pairwise(path), 2):
            if after > cap:
                origin = None
            elif before > cap:
                origin = n
        decision = device.inspect(doc, watch)
        need(
            decision
            == {
                "origin": origin,
                "result": "recheck" if origin is not None else "no_entry",
                "may_display": False,
            }
        )
        if origin is not None:
            result.append({"sku": sku, "origin": origin})
    return result


def exercise(bundle, n, files):
    public = files["catalog"].encode()
    lines = public.splitlines()
    need(len(lines) == n and set(map(int, files["lists"])) == {1, min(5, n), n})
    path = bundle.with_name("watches.jsonl")
    stats = {}
    for key, raw in files["lists"].items():
        k = int(key)
        private = raw.encode()
        path.write_bytes(private)
        need(len(private.splitlines()) == k)
        expected = individual(lines, private)
        output = subprocess.run(
            [sys.executable, "-I", "-B", bundle, "scan", path],
            cwd=bundle.parent,
            input=public,
            capture_output=True,
            check=True,
            timeout=20,
        )
        need(not output.stderr)
        need(
            json.loads(output.stdout)
            == {
                "catalog": n,
                "checked": k,
                "rechecks": expected,
                "may_display": False,
            }
        )
        stats[key] = {
            "rechecks": len(expected),
            "private_bytes": len(private),
            "matched_public_bytes": sum(len(line) + 1 for line in lines[:k]),
            "stdout_bytes": len(output.stdout),
        }
    need(stats[str(n)]["matched_public_bytes"] == len(public))
    return {"catalog_bytes": len(public), "watched": stats}


def report():
    stores, lists = sources()
    sizes = {LIMIT}
    for group in (stores, lists):
        for row in group.values():
            sizes.update(row["sizes"])
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / "Latch.zip"
        bundle.write_bytes(kit.build()[1])
        runs = {
            str(n): exercise(bundle, n, files) for n, files in exports(sorted(sizes))
        }
    checks = Counter()
    for run in runs.values():
        for k, result in run["watched"].items():
            checks.update(zip_scans=1, decisions=int(k), rechecks=result["rechecks"])
    return {
        "sources": {"folio": folio.PIN, "interest": WEB_PIN},
        "scope": "Separate size distributions only. Synthetic four-snapshot scans, no timing, adoption or delivery measurement.",
        "sizes": ["min", "p50", "p95", "p99", "max"],
        "thresholds": "ge10 and ge100 count lists with that many items or more if the whole list is checked once.",
        "bytes": "Raw JSONL with LF. Matched bytes count only watched public lines. Every scan reads the entire catalog.",
        "fixture": "Five-character SKUs, 3000 KRW shipping, repeating caps of 100000 to 100002 KRW, first 1, 5 or all products watched.",
        "branch_editions": stores,
        "inferred_lists": lists,
        "verified": dict(checks),
        "synthetic": runs,
    }


if __name__ == "__main__":
    result = report()
    need(folio.canonical(result) == OUT.read_bytes())
    print(result["branch_editions"], result["inferred_lists"])
