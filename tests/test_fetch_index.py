"""Recompute public catalog costs and freshness from local OpenClaw observations."""

import json
import unittest
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/fetch-index.json"
SKUS = [f"Q{i:02d}" for i in range(1, 13)]


def compact(data):
    return len(json.dumps(data, separators=(",", ":")).encode())


def eligible(pair):
    price, stock = pair
    return price <= 700000 and stock == 1


class FetchIndex(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.sparse, cls.churn = cls.data["campaigns"]

    def test_revision_history_includes_rollback_and_unchanged_price(self):
        self.assertEqual(self.data["openclaw"], "2026.12.12")
        self.assertEqual(self.data["limit"], 700000)
        self.assertEqual(self.data["skus"], SKUS)
        for group, name, n in ((self.sparse, "sparse", 20), (self.churn, "churn", 6)):
            self.assertEqual((group["id"], len(group["frames"])), (name, n))
            history = {}
            for frame in group["frames"]:
                self.assertEqual(len(frame), 12)
                for sku, (rev, price, stock) in zip(SKUS, frame, strict=True):
                    self.assertIn(stock, (0, 1))
                    self.assertGreater(price, 0)
                    self.assertGreater(rev, 0)
                    self.assertEqual(
                        history.setdefault((sku, rev), (price, stock)), (price, stock)
                    )
        f = self.sparse["frames"]
        self.assertEqual(f[2][0], [2, 700000, 0])
        self.assertEqual(f[7][0], f[0][0])
        self.assertEqual(f[3][2][1], 690000)
        self.assertEqual(f[5][2], f[0][2])
        self.assertEqual(f[9][4][1:], f[0][4][1:])
        self.assertNotEqual(f[9][4][0], f[0][4][0])

    def expected_calls(self, mode, supplied, row, cached):
        requests = []
        flags = []

        def check(path, size, cacheable):
            hit = cacheable and path in cached
            flags.append(int(hit))
            if not hit:
                requests.append([path, size])
                if cacheable:
                    cached.add(path)

        if mode == "prices":
            body = {
                "currency": "KRW",
                "products": dict(
                    zip(SKUS, [item[1:] for item in supplied], strict=True)
                ),
            }
            check("/prices", compact(body), False)
        else:
            if mode in ("index", "lagged_index"):
                heads = [item[0] for item in supplied]
                self.assertEqual(row["head"], heads)
                check(
                    "/index",
                    compact(dict(zip(SKUS, heads, strict=True))),
                    False,
                )
            for sku, (rev, price, stock) in zip(SKUS, supplied, strict=True):
                body = self.data["layout"].format(sku=sku, price=price, stock=stock)
                suffix = f"?rev={rev}" if "head" in row else ""
                check(f"/{sku}{suffix}", len(body.encode()), mode != "fresh")
        return flags, requests

    def test_receipts_reconcile_against_http_paths_and_bytes(self):
        for campaign in self.data["campaigns"]:
            frames = campaign["frames"]
            for mode, result in campaign["lanes"].items():
                cached = set()
                totals = dict.fromkeys(
                    (
                        "reads",
                        "requests",
                        "bodyBytes",
                        "changes",
                        "missedChanges",
                        "stale",
                        "missedCandidates",
                        "falseCandidates",
                    ),
                    0,
                )
                for t, (frame, row) in enumerate(
                    zip(frames, result["observations"], strict=True)
                ):
                    current = [item[1:] for item in frame]
                    supplied = frame
                    if mode == "lagged_index" and t in (2, 8):
                        supplied = frames[t - 1]
                    flags, requests = self.expected_calls(mode, supplied, row, cached)
                    self.assertEqual(row["cached"], flags)
                    self.assertEqual(row["get"], requests)
                    totals["reads"] += len(flags)
                    totals["requests"] += len(requests)
                    totals["bodyBytes"] += sum(size for _, size in requests)
                    for i, (actual, reading) in enumerate(
                        zip(current, row["seen"], strict=True)
                    ):
                        truth = frames[0] if mode == "default" else supplied
                        self.assertEqual(reading, truth[i][1:])
                        stale = actual != reading
                        changed = bool(t and actual != frames[t - 1][i][1:])
                        totals["changes"] += changed
                        totals["stale"] += stale
                        totals["missedChanges"] += stale and changed
                        totals["missedCandidates"] += eligible(actual) and not eligible(
                            reading
                        )
                        totals["falseCandidates"] += eligible(reading) and not eligible(
                            actual
                        )
                self.assertEqual(totals, result["totals"])

    def test_sales_and_costs_in_both_regimes(self):
        for campaign, changes in ((self.sparse, 14), (self.churn, 60)):
            methods = {k: v["totals"] for k, v in campaign["lanes"].items()}
            for lane in ("fresh", "index", "prices"):
                self.assertEqual(methods[lane]["changes"], changes)
                self.assertEqual(methods[lane]["stale"], 0)
                self.assertEqual(methods[lane]["falseCandidates"], 0)
                self.assertEqual(methods[lane]["missedCandidates"], 0)
            self.assertGreater(methods["default"]["missedChanges"], 0)
            self.assertGreater(methods["default"]["falseCandidates"], 0)
            self.assertGreater(methods["default"]["missedCandidates"], 0)
            for metric in ("requests", "bodyBytes"):
                self.assertLess(methods["prices"][metric], methods["index"][metric])
                if campaign is self.sparse:
                    self.assertLess(methods["index"][metric], methods["fresh"][metric])
                else:
                    self.assertGreater(
                        methods["index"][metric], methods["fresh"][metric]
                    )
        delayed = self.sparse["lanes"]["lagged_index"]["totals"]
        self.assertEqual(delayed["falseCandidates"], 1)
        self.assertEqual(delayed["missedCandidates"], 1)
        self.assertEqual(delayed["missedChanges"], 2)
