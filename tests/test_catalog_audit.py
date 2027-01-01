"""Readiness diagnostics on synthetic public product records."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools.catalog_audit import audit

ROOT = Path(__file__).resolve().parents[1]
NOW = "2025-03-09T12:00:00Z"
LATER = "2025-03-10T12:00:00+05:45"
ARGS = {"scope": "USD-US-all-in", "observed_at": NOW}
FLAGS = {
    "through_zone": "America/New_York",
    "price_instant": True,
    "fixed_shipping": "2.99",
}


def product(sku, deadline=LATER, shipping=None, *, alternate=False):
    offer = {
        "@type": "Offer",
        "price": "39.99",
        "priceCurrency": "USD",
        "availability": "https://schema.org/InStock",
    }
    if deadline is not None:
        offer["priceValidUntil" if alternate else "validThrough"] = deadline
    if shipping is not None:
        offer["shippingDetails"] = {
            "@type": "OfferShippingDetails",
            "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "US"},
            "shippingRate": {
                "@type": "MonetaryAmount",
                "currency": "USD",
                "value": shipping,
            },
        }
    return {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": sku,
        "offers": offer,
    }


def raw(*items):
    return json.dumps(items).encode()


def cli(data, *options, source="-"):
    return subprocess.run(
        [
            sys.executable,
            "-B",
            "tools/catalog_audit.py",
            source,
            "--observed-at",
            NOW,
            "--scope",
            ARGS["scope"],
            *options,
        ],
        cwd=ROOT,
        capture_output=True,
        input=data,
        check=False,
    )


class AuditTests(unittest.TestCase):
    def test_overlap_and_independent_whole_feed_verdict(self):
        data = raw(
            product("A", shipping="2.99"),
            product("B", "2025-03-09", alternate=True),
            product("C", alternate=True),
            product("D", None),
            product("E", shipping="3.01"),
        )
        report = audit(data, **ARGS, **FLAGS)
        self.assertEqual(report["rows"], 5)
        self.assertEqual(sum(report["deadline"].values()), 5)
        self.assertEqual(report["deadline"]["valid_through"], 2)
        self.assertEqual(report["missing_shipping"], 3)
        for kind in ("missing", "zoned_timestamp", "date_only"):
            self.assertEqual(report["missing_shipping_by_deadline"][kind], 1)
        self.assertEqual(report["baseline"]["rows_passing"], 2)
        self.assertEqual(report["selected"]["rows_passing"], 3)
        self.assertEqual((report["gained"], report["lost"]), (2, 1))
        self.assertFalse(report["selected"]["whole_file_passes"])

    def test_no_inferred_shipping_or_expiry(self):
        data = raw(product("Q", "2025-03-09", alternate=True))
        for flags in (
            {},
            {"fixed_shipping": "0", "price_instant": True},
            {"through_zone": "UTC"},
        ):
            report = audit(data, **ARGS, **flags)
            self.assertEqual(report["selected"]["rows_passing"], 0)
            self.assertEqual(report["policy_supplied"], bool(flags))
        self.assertTrue(audit(data, **ARGS, **FLAGS)["selected"]["whole_file_passes"])

    def test_unknown_conflicting_and_invalid_are_never_imputed(self):
        unsupported = product("A")
        unsupported["offers"] = [unsupported["offers"]]
        conflict = product("B")
        conflict["offers"]["priceValidUntil"] = LATER
        broken = product("C")
        broken["offers"]["shippingDetails"] = None
        data = raw(
            unsupported,
            conflict,
            broken,
            product("D", "2025-02-29", alternate=True),
            product("E", "2025-03-09T17:00", alternate=True),
        )
        report = audit(data, **ARGS, **FLAGS)
        self.assertEqual(report["deadline"]["unsupported_offer"], 1)
        self.assertEqual(report["deadline"]["conflict"], 1)
        self.assertEqual(report["deadline"]["invalid"], 2)
        self.assertEqual(report["missing_shipping"], 3)
        self.assertEqual(report["selected"]["rows_passing"], 0)

    def test_duplicate_sku_across_group_and_missing_identity(self):
        child = product("Q")
        del child["@context"]
        child["isVariantOf"] = {"@id": "#G"}
        group = {
            "@type": "ProductGroup",
            "@context": "https://schema.org",
            "@id": "#G",
            "hasVariant": [child, {**child, "sku": "S"}],
        }
        report = audit(raw(product("Q"), group, product(None)), **ARGS, **FLAGS)
        self.assertEqual(report["identity_blocks"]["duplicate_sku"], 2)
        self.assertEqual(report["identity_blocks"]["invalid_sku"], 1)
        self.assertEqual(report["selected"]["rows_passing"], 1)
        self.assertFalse(report["selected"]["whole_file_passes"])
        group["hasVariant"][0]["@id"] = "#G"
        blocked = audit(raw(group), **ARGS, **FLAGS)
        self.assertEqual(blocked["identity_blocks"]["ambiguous_id"], 2)
        self.assertEqual(blocked["selected"]["rows_passing"], 0)

    def test_compilable_expired_and_sold_out_are_unavailable(self):
        sold = product("Q", shipping="0")
        sold["offers"]["availability"] = "https://schema.org/OutOfStock"
        report = audit(raw(sold, product("S", NOW, "0")), **ARGS)
        self.assertEqual(report["baseline"], report["selected"])
        self.assertTrue(report["baseline"]["whole_file_passes"])
        self.assertEqual(report["baseline"]["rows_passing"], 2)
        self.assertEqual(report["baseline"]["available_at_observation"], 0)

    def test_many_rows_use_one_batch_not_one_process_per_product(self):
        data = raw(*(product(str(i)) for i in range(250)))
        with patch("tools.catalog_audit.subprocess.run", wraps=subprocess.run) as run:
            report = audit(data, **ARGS, **FLAGS)
        self.assertLessEqual(run.call_count, 3)
        self.assertEqual(report["selected"]["rows_passing"], 250)
        self.assertFalse(report["selected"]["whole_file_passes"])  # >32 blocks

    def test_one_valid_group_allows_bulk_verification_of_both_arms(self):
        group = {
            "@type": "ProductGroup",
            "@context": "https://schema.org",
            "hasVariant": [product(str(i), shipping="2.99") for i in range(150)],
        }
        with patch("tools.catalog_audit.subprocess.run", wraps=subprocess.run) as run:
            report = audit(raw(group), **ARGS, **FLAGS)
        self.assertLessEqual(run.call_count, 3)
        self.assertEqual(report["baseline"], report["selected"])
        self.assertTrue(report["selected"]["whole_file_passes"])
        self.assertEqual(report["selected"]["available_at_observation"], 150)

    def test_cli_status_codes_and_private_values(self):
        data = raw(product("PRIVATE-SKU", alternate=True))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "PRIVATE.json"
            path.write_bytes(data)
            blocked = cli(None, source=str(path))
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(blocked.returncode, 1)
        self.assertFalse(json.loads(blocked.stdout)["selected"]["whole_file_passes"])
        ready = cli(data, "--fixed-shipping", "2.99", "--price-instant")
        self.assertEqual(ready.returncode, 0, ready.stderr)
        for result in (blocked, ready):
            self.assertEqual(result.stderr, b"")
            for private in (b"PRIVATE", b"39.99", b"2.99", b"2025-03"):
                self.assertNotIn(private, result.stdout)
        for failure in (
            cli(b"PRIVATE\xff"),
            cli(b"[]"),
            cli(b"{}"),
            cli(b'[{"@type":"Product","@type":"Product"}]'),
            cli(None, source="PRIVATE"),
            cli(data, "--fixed-shipping", "1e2"),
            cli(data, "--through-zone", "PRIVATE"),
            cli(data, "--version", "0"),
            cli(data, "--observed-at", "PRIVATE"),
        ):
            self.assertEqual(failure.returncode, 2)
            self.assertEqual(failure.stdout, b"")
            self.assertNotIn(b"PRIVATE", failure.stderr)
            self.assertLess(len(failure.stderr), 160)
