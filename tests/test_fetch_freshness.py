"""Reconcile saved OpenClaw reads against independent loopback HTTP logs."""

import json
import unittest
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/fetch-freshness.json"
DEFAULTS = {
    "default": {},
    "no_store": {"control": "no-store"},
    "revalidate": {"control": "no-cache, max-age=0, must-revalidate", "etag": True},
    "new_instance": {"recreate": True},
}
FRESH = {
    "client_off": {"ttl": 0},
    "revision_url": {"versioned": True},
    "short_ttl": {"ttl": 0.01, "wait": 850},
}


def request(path, revision):
    return {"path": path, "revision": revision, "status": 200, "ifNoneMatch": None}


class FetchFreshness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())

    def test_transitions_match_real_requests_and_displayed_text(self):
        self.assertEqual(self.data["openclaw"], "2026.12.12")
        self.assertRegex(self.data["node"], r"^v24\.\d+\.\d+$")
        phases = [(1, 1), (1, 2), (1, 3), (2, 2), (2, 3)]
        expected = []
        for row, (name, config) in zip(
            self.data["rows"], (DEFAULTS | FRESH).items(), strict=True
        ):
            self.assertEqual(row["spec"], {"id": name, **config})
            for sample, (first, revision) in zip(row["samples"], phases, strict=True):
                self.assertEqual(
                    (sample["first"], sample["revision"]), (first, revision)
                )
                self.assertEqual(sample["price"], 700000 if revision == 2 else 900000)
                self.assertEqual(sample["extractor"], "readability")
                self.assertEqual(
                    sample["line"],
                    f"SKU Q · Delivered price {sample['received']} KRW · In stock",
                )
                path = f"/{name}/watch{first}/Q"
                if config.get("versioned"):
                    path += f"?rev={revision}"
                sent = int(first == revision or name in FRESH)
                self.assertEqual(sample["requests"], sent)
                self.assertIs(sample["cached"], None if sent else True)
                if sent:
                    expected.append(request(path, revision))
        self.assertEqual(self.data["calls"], expected)
        self.assertEqual(len(expected), 23)

    def test_missed_start_and_stale_discount_are_separate(self):
        for row in self.data["rows"]:
            name = row["spec"]["id"]
            errors = [
                (s["first"], s["revision"])
                for s in row["samples"]
                if s["received"] != s["price"]
            ]
            self.assertEqual(errors, [(1, 2), (2, 3)] if name in DEFAULTS else [])
            if name in DEFAULTS:
                self.assertEqual(
                    [s["received"] for s in row["samples"]],
                    [900000, 900000, 900000, 700000, 700000],
                )

    def test_known_unchanged_revision_vs_uncached_and_ordinary_urls(self):
        normal, uncached, versioned = self.data["repeat"]
        self.assertEqual(normal["spec"], {"id": "default", "path": "/repeat/Q"})
        self.assertEqual(
            uncached["spec"], {"id": "client_off", "path": "/repeat/Q?rev=2", "ttl": 0}
        )
        self.assertEqual(
            versioned["spec"], {"id": "revision_url", "path": uncached["spec"]["path"]}
        )
        for row, count in ((normal, 1), (uncached, 21), (versioned, 1)):
            self.assertEqual(row["columns"], ["received", "requests", "cached"])
            self.assertEqual((row["price"], row["revision"]), (700000, 2))
            self.assertEqual(
                row["reads"],
                [[700000, 1, None]] * count + [[700000, 0, True]] * (21 - count),
            )
            self.assertEqual(row["calls"], [request(row["spec"]["path"], 2)] * count)
