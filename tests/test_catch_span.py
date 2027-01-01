"""Replay the pinned WooCommerce and isolated display trial without a service."""

import json
import unittest
from copy import deepcopy
from itertools import product
from unittest.mock import Mock, patch

from optional import catch_span as c

ARM = "api-bands-100000"
FORMATS = ("api", "html")
METHODS = ("seen", "clock", "pair", "peak", "bands", "full")
CAPS = (99000, 100000)


class TestSpan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = c.read()
        cls.waves = cls.doc["waves"]
        cls.ids = c.ref.identities(cls.waves[0]["edits"][0])
        cls.rows = c.audit(cls.doc)

    def test_all_arms_match_the_same_product_and_private_thresholds(self):
        lanes = {
            f"{kind}-{mode}-{cap}": (kind, mode, cap)
            for kind, mode, cap in product(FORMATS, METHODS, CAPS)
        }
        self.assertEqual(c.run.LANES, lanes)
        self.assertEqual(len(self.rows), 22)
        self.assertEqual(sum(map(len, self.rows)), 528)
        for wave, scores in zip(self.waves, self.rows, strict=True):
            self.assertEqual(set(scores), set(lanes))
            for cap in CAPS:
                # An independent chronological oracle uses saved totals, never
                # when the reader received the response or when a card appeared.
                origin = None
                over = False
                for edit in wave["edits"]:
                    total = edit["unit"] + edit["fee"]
                    if total > cap:
                        origin = None
                    elif over:
                        origin = edit["saved"]
                    over = total > cap
                end = wave["edits"][-1]["sale"]
                cutoff = None if origin is None else min(end, origin + 5000)
                allowed = (
                    wave["case"] not in ("withdraw", "cart")
                    and cutoff is not None
                    and cutoff - (wave["t"] + wave["lag"]) > 3630
                )
                for kind, mode in product(FORMATS, METHODS):
                    item = scores[f"{kind}-{mode}-{cap}"]
                    self.assertEqual((item["origin"], item["cutoff"]), (origin, cutoff))
                    self.assertEqual(item["eligible"], allowed)
                    self.assertEqual(item["false"], item["shown"] and not allowed)
                    if item["timely"]:
                        self.assertTrue(allowed and item["shown"])
                        self.assertGreater(item["margin"], 0)
                        self.assertGreaterEqual(item["ms"], 3000)
                        self.assertEqual(item["runs"], 1)
                        self.assertEqual(item["wrong"], 0)

    def test_bodies_do_not_depend_on_private_limit(self):
        for wave in self.waves:
            for kind, mode in product(FORMATS, METHODS):
                a, b = (wave["logs"][f"{kind}-{mode}-{cap}"] for cap in CAPS)
                for key in ("first", "last"):
                    if key == "last" and wave["case"] == "withdraw":
                        self.assertNotIn(key, a)
                        self.assertNotIn(key, b)
                    else:
                        self.assertEqual(a[key]["body"], b[key]["body"])

    def test_observed_arm_pairs_and_pixel_coverage(self):
        stats = c.summary(self.rows)
        self.assertEqual(sum(v["samples"] for v in stats.values()), 323352)
        self.assertEqual(sum(v["unknown"] for v in stats.values()), 6)
        self.assertFalse(any(v["wrong"] or v["unresolved"] for v in stats.values()))
        self.assertFalse(any(s["runs"] > 1 for w in self.rows for s in w.values()))
        for kind in FORMATS:
            arms = [stats[f"{kind}-{mode}"] for mode in METHODS]
            self.assertEqual([s["eligible"] for s in arms], [28] * 6)
            self.assertEqual([s["timely"] for s in arms], [13, 13, 25, 26, 27, 27])
            self.assertEqual([s["false"] for s in arms], [8, 4, 2, 0, 0, 0])
            self.assertEqual([s["carts"] for s in arms], [24, 20, 30, 30, 30, 30])
        for scores in self.rows:
            for mode, cap in product(METHODS, CAPS):
                a, b = (scores[f"{kind}-{mode}-{cap}"] for kind in FORMATS)
                for field in ("eligible", "shown", "timely", "false"):
                    self.assertEqual(a[field], b[field])

    def test_checkout_delay_can_exhaust_even_the_complete_history_budget(self):
        delay = self.rows[c.run.CASES.index(("delay", 330))]
        for kind in FORMATS:
            peak = delay[f"{kind}-peak-99000"]
            self.assertTrue(peak["eligible"])
            self.assertFalse(peak["shown"])
            self.assertLess(peak["bound"], peak["origin"])
            for method in ("bands", "full"):
                a, b = (delay[f"{kind}-{method}-{cap}"] for cap in CAPS)
                self.assertTrue(a["timely"])
                self.assertTrue(b["eligible"])
                self.assertFalse(b["shown"])
                self.assertLess(b["origin"], a["origin"])
                self.assertEqual(a["bound"], a["origin"])
                self.assertEqual(b["bound"], b["origin"])
        for field in ("late", "cart"):
            wave = self.sample("delay")
            log = wave["logs"][ARM]
            if field == "late":
                log["late"] = log["review"]["until_ms"] - 3631
            else:
                log["cart"]["at"] = log["request"] + 329
            self.reject(wave, "delay")

    def test_aggregates_include_negative_controls_and_total_wire_bytes(self):
        stats = c.summary(self.rows)
        self.assertEqual(len(stats), 12)
        self.assertEqual(
            sum(s["tls"] for s in stats.values()),
            sum(v["bytes"] for v in self.waves[-1]["stats"].values()),
        )
        self.assertEqual(
            sum(s["carts"] for s in stats.values()),
            sum(v["check"] for v in self.waves[-1]["stats"].values()),
        )
        for kind, mode in product(FORMATS, METHODS):
            key = f"{kind}-{mode}"
            lanes = [key + "-" + str(cap) for cap in CAPS]
            values = [s[k] for s in self.rows for k in lanes]
            self.assertEqual(len(values), 44)
            self.assertEqual(
                stats[key]["body"],
                sum(
                    len(w["logs"][k][point]["body"].encode())
                    for w in self.waves
                    for k in lanes
                    for point in ("first", "last")
                    if point in w["logs"][k]
                ),
            )
            self.assertEqual(
                stats[key]["minimum"],
                min((r["margin"] for r in values if r["timely"]), default=None),
            )
            for control in ("withdraw", "cart", "short"):
                trial = self.rows[c.run.CASES.index((control, 330))]
                for lane in lanes:
                    self.assertFalse(trial[lane]["eligible"] or trial[lane]["shown"])
                    self.assertEqual(trial[lane]["carts"], int(control == "cart"))

    def test_pinned_input_rejects_changed_bytes_or_duplicate_keys(self):
        raw = c.run.FILE.read_bytes()
        wrong = Mock()
        wrong.read_bytes.return_value = raw + b" "
        with patch.object(c.run, "FILE", wrong), self.assertRaises(ValueError):
            c.read()
        # Isolate the decoder from its outer digest gate as well.
        for data in (b'{"a":1,"a":1}', b'{ "a":1}'):
            wrong.read_bytes.return_value = data
            with (
                patch.object(c.run, "FILE", wrong),
                patch.object(c, "PIN", c.digest(data)),
                self.assertRaises(ValueError),
            ):
                c.read()

    def test_sources_orders_schedule_and_missing_waves(self):
        self.assertEqual(self.doc["before"]["orders"], 0)
        altered = dict(self.doc["before"], orders=1)
        for doc in (
            dict(self.doc, before=altered, after=altered),
            dict(self.doc, after=altered),
            dict(self.doc, sources=dict(self.doc["sources"], reader="0" * 64)),
            dict(self.doc, templates={}),
            dict(self.doc, waves=self.waves[:1]),
            dict(self.doc, waves=[self.waves[0], self.waves[0]]),
            dict(self.doc, waves=[self.waves[1], self.waves[0]]),
        ):
            with self.assertRaises(ValueError):
                c.audit(doc)

    def reject(self, wave, case="fresh"):
        i = c.run.CASES.index((case, 330))
        previous = self.waves[i - 1]["stats"] if i else {}
        with self.assertRaises(ValueError):
            c.wave(wave, c.run.CASES[i], self.ids, previous)

    def sample(self, case="fresh"):
        return deepcopy(self.waves[c.run.CASES.index((case, 330))])

    def test_merchant_proof_and_timing(self):
        for key in (
            "time",
            "observed",
            "fee",
            "price",
            "stock",
            "end",
            "edited",
            "product",
            "csv",
            "cart",
            "slot",
            "lag",
        ):
            with self.subTest(key=key):
                wave = self.sample()
                edit = wave["edits"][-1]
                if key == "time":
                    edit["saved"] = edit["prepared"] + 1
                elif key == "observed":
                    edit["observed"] += 60
                elif key == "fee":
                    edit["fee"] += 1
                elif key == "price":
                    edit["unit"] -= 1
                elif key == "stock":
                    edit["product"]["stock"] = False
                elif key == "end":
                    edit["sale"] += 1
                elif key == "edited":
                    edit["posted"] = edit["sale"]
                elif key == "product":
                    edit["product"]["html"] += " "
                elif key == "csv":
                    edit["csv"] = edit["csv"].replace("in_stock", "out_of_stock")
                elif key == "cart":
                    edit["cart"]["total"] += 1
                elif key == "slot":
                    wave["t"] += 1
                elif key == "lag":
                    wave["lag"] += 1
                self.reject(wave)

    def test_device_clocks_bodies_and_repeated_permission(self):
        for key in (
            "before",
            "late",
            "body",
            "html",
            "claim",
            "decision",
            "until",
            "identifier",
            "reopen",
            "duplicate",
            "duration",
            "issue",
            "total",
            "delay",
        ):
            with self.subTest(key=key):
                wave = self.sample()
                log = wave["logs"][ARM]
                if key == "before":
                    log["last"]["at"] = wave["t"] + wave["lag"] - 1
                elif key == "late":
                    log["last"]["end"] = wave["edits"][-1]["sale"]
                elif key == "body":
                    data = json.loads(log["last"]["body"])
                    data["rows"][0][0] -= 1
                    log["last"]["body"] = c.P.encode(data).decode()
                elif key == "html":
                    wave["logs"]["html-full-99000"]["last"]["body"] += " "
                elif key == "claim":
                    log["review"]["from_ms"] -= 1
                elif key == "decision":
                    log["review"]["action"] = "quiet"
                elif key == "until":
                    log["card"]["remove_by_ms"] += 1
                elif key == "identifier":
                    log["identifier"] += 1
                elif key == "reopen":
                    log["reopen"]["allow"] = True
                elif key == "duplicate":
                    log["repeat"] = dict(log["card"])
                elif key == "duration":
                    log["card"]["duration_ms"] = 2999
                elif key == "issue":
                    log["card"]["issued_ms"] = log["review"]["until_ms"] - 3630
                elif key == "total":
                    log["card"]["total"] -= 1
                elif key == "delay":
                    log["done"] = log["received"] - 1
                self.reject(wave)

    def test_missing_arms_tls_and_counter_deltas(self):
        for section in ("logs", "stats"):
            for change in ("missing", "extra"):
                wave = self.sample()
                if change == "missing":
                    del wave[section][ARM]
                else:
                    wave[section]["extra"] = wave[section][ARM]
                self.reject(wave)
        for key in ("bytes", "check", "revision", "bad", "busy", "errors"):
            wave = self.sample()
            wave["stats"][ARM][key] += 1
            self.reject(wave)
        wave = self.sample("stale")
        wave["stats"][ARM]["cpu_us"] = self.waves[0]["stats"][ARM]["cpu_us"] - 1
        self.reject(wave, "stale")

    def test_pixel_records_and_multiple_sends(self):
        for key in (
            "missing",
            "extra",
            "duplicate",
            "wrong",
            "sample_count",
            "timestamp",
            "identifier",
            "unrecorded",
        ):
            with self.subTest(key=key):
                wave = self.sample()
                frames = c.recorded.expand(wave["frames"])
                f = frames[ARM]
                if key == "missing":
                    del frames[ARM]
                elif key == "extra":
                    frames["extra"] = f
                elif key == "duplicate":
                    f["sends"].append(f["sends"][0])
                elif key == "wrong":
                    next(g for g in f["trace"] if g[1] == "exact")[1] = "wrong"
                elif key == "sample_count":
                    f["samples"] -= 1
                elif key == "timestamp":
                    f["trace"][0][2][0] = -1
                elif key == "identifier":
                    f["sends"][0][1] += 1
                elif key == "unrecorded":
                    f["sends"].clear()
                wave["frames"] = c.run.signal.compact(frames)
                self.reject(wave)

    def test_withdrawal_cart_availability_and_expiry(self):
        for key, value in (("withdraw", 1), ("last", {}), ("request", 1), ("cart", {})):
            wave = self.sample("withdraw")
            wave["logs"][ARM][key] = value
            self.reject(wave, "withdraw")
        wave = self.sample("cart")
        wave["logs"][ARM]["cart"] = {"status": "available"}
        self.reject(wave, "cart")
        wave = self.sample("short")
        wave["logs"][ARM]["review"]["action"] = "check"
        self.reject(wave, "short")
        for key, value in (
            ("stock", 1),
            ("fee", 0),
            ("currency", "USD"),
            ("quantity", 2),
            ("total", 99001),
            ("at", 1),
            ("until", 10**13),
        ):
            with self.subTest(key=key):
                wave = self.sample()
                wave["logs"][ARM]["cart"][key] = value
                self.reject(wave)
