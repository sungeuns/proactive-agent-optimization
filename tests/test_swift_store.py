"""Validate single-store lab boundaries without starting a service or touching WordPress."""

import json
import os
import shutil
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import swift_store as lab
from tools import swift

KEY = "synthetic.cart.key"


class RequestPolicy(unittest.TestCase):
    def test_only_fixed_public_and_fresh_cart_reads(self):
        for path in (lab.PRODUCT, lab.CART, lab.HTML):
            self.assertTrue(lab.allowed("GET", path, None, b""))
            self.assertFalse(lab.allowed("GET", path, KEY, b""))
            self.assertFalse(lab.allowed("GET", path, None, b"{}"))
            self.assertFalse(lab.allowed("GET", path + "?view=other", None, b""))
        self.assertFalse(lab.allowed("GET", lab.PRODUCT[:-1] + "2", None, b""))

    def test_post_uses_one_guest_and_the_fixed_pair(self):
        packet = swift.request(KEY, 11)
        for step, route in zip(packet["requests"], lab.WRITES, strict=True):
            raw = json.dumps(step["body"], sort_keys=True).encode()
            self.assertTrue(lab.allowed("POST", route, KEY, raw))
            self.assertFalse(lab.allowed("POST", route, None, raw))
            self.assertFalse(lab.allowed("POST", route, KEY + "!", raw))
        self.assertTrue(lab.allowed("POST", lab.BATCH, KEY, lab.c.compact(packet)))
        self.assertFalse(lab.allowed("POST", lab.BATCH, "other", lab.c.compact(packet)))
        self.assertFalse(lab.allowed("POST", lab.CART + "/apply-coupon", KEY, b"{}"))

    def test_no_batch_reordering_extra_writes_or_changed_customer(self):
        good = swift.request(KEY, 11)
        for case in (
            "reverse",
            "omit",
            "extra",
            "destination",
            "nonce",
            "bool",
            "route",
            "verb",
            "unknown",
        ):
            packet = deepcopy(good)
            rows = packet["requests"]
            if case == "reverse":
                rows.reverse()
            elif case == "omit":
                rows.pop()
            elif case == "extra":
                rows.append(rows[1])
            elif case == "destination":
                rows[0]["body"]["shipping_address"]["postcode"] = "00000"
            elif case == "nonce":
                rows[0]["headers"]["Nonce"] = "unexpected"
            elif case == "bool":
                rows[1]["body"]["quantity"] = True
            elif case == "route":
                rows[0]["path"] = "/wc/store/v1/checkout"
            elif case == "verb":
                rows[1]["method"] = "DELETE"
            else:
                packet["extra"] = 1
            with self.subTest(case=case):
                self.assertFalse(
                    lab.allowed("POST", lab.BATCH, KEY, lab.c.compact(packet))
                )
        for bad in (
            b"{}",
            b"broken",
            b'{"id":11,"id":11,"quantity":1}',
            b'{"id":12,"quantity":1}',
        ):
            self.assertFalse(lab.allowed("POST", lab.WRITES[1], KEY, bad))

    def test_response_metrics_are_anonymous_and_status_matched(self):
        record = {"status": 207, "sql": 74, "callbacks": 3, "cpu_us": 44645}
        self.assertEqual(lab.measurement(lab.c.compact(record), 207), record)
        for change in (
            {"status": 200},
            {"sql": -1},
            {"callbacks": False},
            {"cpu_us": 1.1},
            {"raw": "hidden"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                lab.measurement(lab.c.compact(record | change), 207)

    @unittest.skipUnless(
        shutil.which("/usr/bin/time") and Path("/proc/self/status").exists(),
        "Linux GNU time",
    )
    def test_local_benchmark_plumbing_without_a_database(self):
        server = SimpleNamespace(pid=os.getpid(), lab=None)

        def read():
            subprocess.run(
                [sys.executable, "-B", "-c", "pass", "next_store"], check=True
            )
            return {"sku": "LEAD-B", "unit": 100000, "sale": False}

        def fetch(path, html=False):
            if html:
                self.assertEqual(path, lab.HTML)
                return b'<p class="price"><bdi>100,000<span></span></bdi></p>', None
            self.assertEqual(path, lab.PRODUCT)
            return b'{"sku":"LEAD-B","prices":{"price":"100000"},"on_sale":false}', None

        with patch.object(lab.c, "HTTPS", return_value=fetch):
            result = lab.benchmark(read, server, 2)
        self.assertEqual(result["pairs"], 2)
        self.assertTrue(all(value > 0 for value in result.values()))
