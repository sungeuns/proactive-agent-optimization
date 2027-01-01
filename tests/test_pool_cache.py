import hashlib
import json
import unittest

from optional import pool_cache as c


class PoolCache(unittest.TestCase):
    @staticmethod
    def records(follow=False):
        path = c.REPORT.with_name("pool-cache-follow.json") if follow else c.REPORT
        return json.loads(path.read_bytes())

    def test_public_prices_match(self):
        for price in (c.SALE, c.NORMAL):
            html, markup = [c.render(f, price) for f in c.FORMATS]
            self.assertTrue(markup.startswith(html))
            self.assertEqual(c.parse("html", html), price)
            self.assertEqual(c.parse("markup", markup), price)
            with self.assertRaises(ValueError):
                c.parse("markup", markup.replace(b'"price": ', b'"wrong": '))

    def test_private_receipts_are_individual_and_expire(self):
        for uid in range(200):
            body = json.dumps([uid, c.SALE, c.SALE + uid % c.CLIENTS])
            self.assertTrue(c.admit(body, uid, 349, 350))
            self.assertFalse(c.admit(body, uid, 350, 350))
            self.assertFalse(c.admit(body, uid, -1, 350))
            with self.assertRaises(ValueError):
                c.admit(body, (uid + 100) % 200, 100, 350)
            with self.assertRaises(ValueError):
                c.admit(json.dumps([uid, c.SALE, 99999]), uid, 100, 350)

    def test_version_scope(self):
        for mode in c.MODES:
            a = c.request_url(mode, "html", 0, 1, 0)
            b = c.request_url(mode, "html", 0, 1, 1)
            d = c.request_url(mode, "html", 0, 2, 0)
            self.assertEqual(a == b, mode != "split")
            self.assertEqual(a == d, mode in ("long", "second", "off"))
        config = c.config(1234, 5678, True)
        self.assertIn("proxy_cache_lock_timeout 100ms", config)
        self.assertIn("proxy_cache_lock_timeout 200ms", config)
        self.assertIn("listen 127.0.0.1:1234", config)
        self.assertEqual(config.count("proxy_set_header Cookie"), 1)
        self.assertIn(
            "proxy_cache off", config.split("location = /quote")[1].split("}")[0]
        )

    def test_observations(self):
        expected = (
            "14bdc6eeadd94c360626a50fa601b50ce1ae1da68d910e621493903c24ecaaa8",
            "71a8550bf4d0e697fdccdf4e8142a286b3bfc4e811199ffd2ff200c112eba56a",
        )
        for follow, digest in enumerate(expected):
            path = c.REPORT.with_name("pool-cache-follow.json") if follow else c.REPORT
            raw = path.read_bytes()
            data = json.loads(raw)
            self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)
            validator = c.verify_follow if follow else c.verify
            self.assertEqual(validator(data), 834 if follow else 396)
            row = data["trials"][0]["rows"][0]
            for field in (
                "accepted",
                "public",
                "private",
                "finish_max_ms",
                "read_p95_ms",
            ):
                row[field] += 1
                with self.assertRaises(ValueError):
                    validator(data)
                row[field] -= 1
            data["trials"].pop()
            with self.assertRaises(ValueError):
                validator(data)

    def test_never_double_count_markup_as_buyers(self):
        data = self.records()
        for mode in c.MODES:
            for duration in c.DURATIONS:
                for kind in c.FORMATS:
                    trials = [
                        t
                        for t in data["trials"]
                        if t["mode"] == mode and t["duration"] == duration
                    ]
                    self.assertEqual(len(trials), 2)
                    for t in trials:
                        rows = [r for r in t["rows"] if r["format"] == kind]
                        self.assertEqual(len(rows), 3)
                        expected = {
                            "off": 300,
                            "open": 300,
                            "split": 300,
                            "second": 201,
                            "long": 1,
                            "lock": 3,
                            "warm": 3,
                        }
                        self.assertEqual(sum(r["public"] for r in rows), expected[mode])
                        success = 0 if mode == "long" else 100
                        if mode == "lock" and duration == 350:
                            success = 1
                        self.assertEqual(sum(r["accepted"] for r in rows), success)

    def test_rule_changes_and_signal_cost(self):
        data = self.records(True)
        for trial in data["trials"]:
            mode, latency = trial["mode"], trial["origin_ms"]
            for row in trial["rows"]:
                if mode in ("warm", "lock", "late"):
                    self.assertEqual(row["public"], 1)
                    self.assertEqual(
                        row["accepted"], {"warm": 100, "lock": 1, "late": 0}[mode]
                    )
                if mode == "wait100":
                    self.assertEqual(row["public"], 100 if latency == 160 else 1)
                if mode == "late":
                    self.assertEqual(row["private"], 0 if latency == 160 else 100)
                    self.assertGreaterEqual(row["first_ms"], 250 + latency)
