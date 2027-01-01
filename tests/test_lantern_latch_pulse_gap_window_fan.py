"""Check the recorded HTTP experiment without creating sockets."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_fan as lab


class Public(unittest.TestCase):
    def test_current_and_history_on_identical_private_readers(self):
        for device in range(5):
            # Independent reverse scan for the last above-cap observation.
            active = {}
            direct = {}
            for index, (sku, opening, price, changes) in enumerate(lab.CATALOG):
                cap = price + 500 * ((device + index // 5) % 5)
                if opening > cap:
                    direct[sku] = None
                values = [opening, *(amount for _, amount in changes)]
                for j in reversed(range(len(changes))):
                    if values[j] > cap:
                        active[sku] = changes[j][0]
                        break
            self.assertEqual((len(active), len(direct)), (68, 20))
            self.assertEqual(active, lab.expected(device))
            for fmt in ("json", "html"):
                for mode, answer in (("current", direct), ("history", active)):
                    kind = f"{mode}_{fmt}"
                    for t in (lab.BASE, lab.BASE + 920):
                        raw = lab.body(kind, t)
                        self.assertNotRegex(raw, rb"cap|budget|device|user")
                        self.assertEqual(lab.decide(raw, kind, device), (t, answer))

    def test_latest_qualifying_change_is_private(self):
        raw = lab.body("history_json")
        early = lab.decide(raw, "history_json", 4)[1]
        late = lab.decide(raw, "history_json", 0)[1]
        self.assertLess(early["SKU0001"], late["SKU0001"])
        self.assertIn("SKU0000", late)
        self.assertNotIn("SKU0000", early)
        self.assertNotIn("SKU0004", late)

    def test_wrong_price_chronology_or_promised_duration_fails_closed(self):
        raw = lab.body("history_json")
        for path, value in [
            (("firm_until_ms",), lab.BASE + 4999),
            (("items", 0, 0), "SKU0001"),
            (("items", 0, 1), 91999),
            (("items", 0, 2, -1, 0), lab.BASE + 1),
            (("items", 0, 2, -1, 0), lab.BASE - 200000),
        ]:
            doc = json.loads(raw)
            node = doc
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.decide(json.dumps(doc), "history_json", 0)
        with self.assertRaises(ValueError):
            lab.decide(b'{"items":[],' + raw[1:], "history_json", 0)


class Evidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(lab.socket, "socket", side_effect=AssertionError):
            cls.doc = lab.read()

    def test_every_device_got_one_initial_body_per_trial(self):
        rows = self.doc["rows"]
        self.assertEqual(len(rows), 117)
        self.assertEqual(sum(r["n"] for r in rows), 4875)
        self.assertFalse(self.doc["sent"])
        self.assertFalse(self.doc["may_display"])
        for kind, size in (
            ("current_json", 1898),
            ("history_json", 7016),
            ("current_html", 4012),
            ("history_html", 10250),
        ):
            digests = {r["body_sha"] for r in rows if r["kind"] == kind}
            self.assertEqual(len(digests), 1)
            for route in lab.ROUTES:
                for n in (5, 20, 100):
                    v = lab.totals(self.doc, n, route, kind)
                    self.assertEqual(v["runs"], 3)
                    self.assertEqual(v["device_gets"], 3 * n)
                    self.assertEqual(v["prepared"], 3 * (n if route == "direct" else 1))
                    self.assertEqual(v["seller_pushes"], 3 if route == "fan" else 0)
                    self.assertEqual(v["payload"], size)
                    self.assertEqual(
                        v["hits"], 3 * n * (68 if kind.startswith("history") else 20)
                    )
                    self.assertEqual(v["false_current_if_all"], 3 * n * 32)
                    self.assertEqual(
                        v["total_bytes"], v["headers"] + size * v["exchange_count"]
                    )
                    self.assertLess(v["age_us"][1], 870000)

    def test_one_coalesced_refresh_does_not_remove_repeated_deliveries(self):
        for route, initial, extra, gets, seller in (
            ("direct", 716700, 860080, 120, 860080),
            ("cache", 723867, 874416, 2, 14336),
            ("fan", 723878, 874427, 1, 14347),
        ):
            self.assertEqual(
                lab.totals(self.doc, route=route)["total_bytes"], 3 * initial
            )
            for n in (5, 20, 100):
                v = lab.totals(self.doc, n, route, hold=True)
                self.assertEqual(v["refresh"], n // 5)
                self.assertEqual(v["device_gets"], n + n // 5)
                self.assertEqual(v["prepared"], n + n // 5 if route == "direct" else 2)
                self.assertEqual(v["hits"], n * 68)
                self.assertEqual(v["same_price_hits"], n * 48)
                self.assertLess(v["retry_us"][1], 870000)
                self.assertGreaterEqual(v["age_us"][1], 900000)
            self.assertEqual(
                (v["total_bytes"], v["seller_gets"], v["seller_bytes"]),
                (extra, gets, seller),
            )

    def test_age_boundary_and_incomplete_or_altered_proof(self):
        row = self.doc["rows"][-1]
        spec = (100, "fan", "history_json", True)
        edit = deepcopy(row)
        edit["retry_us"][-1] = 870000
        with self.assertRaises(ValueError):
            lab.validate(edit, spec)
        edit["hits"] -= 68
        lab.validate(edit, spec)
        for path in (
            ("hits",),
            ("prepared",),
            ("seller_gets",),
            (
                "age_us",
                -1,
            ),
            ("traffic", "upstream", "requests"),
            ("traffic", "downstream", "response_headers"),
            ("traffic", "push", "request_body"),
        ):
            edit = deepcopy(row)
            node = edit
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = 0
            with self.subTest(path=path), self.assertRaises(ValueError):
                lab.validate(edit, spec)
        with self.assertRaises(ValueError):
            lab.check({**self.doc, "rows": self.doc["rows"][:-1]})
