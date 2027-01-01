"""Read-only checks on actual anonymous responses, URLs, approvals, and screen traces."""

import json
import unittest
from copy import deepcopy
from urllib.parse import parse_qs, urlsplit

from optional import pin_cost, pin_live, pin_span
from tools import pin_kit


class BrowserPrice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.short = json.loads(pin_live.PATH.read_bytes())
        cls.full = json.loads(pin_live.PATH.with_name("pin-full.json").read_bytes())
        cls.cost = json.loads(pin_cost.DEST.read_bytes())

    def test_generated_offline_page_contains_exact_extension(self):
        self.assertEqual(pin_kit.build(), pin_kit.PAGE.read_text(encoding="utf8"))
        self.assertIn("connect-src 'none'", pin_kit.build())

    def test_four_requests_with_echo_and_restart(self):
        for data in (self.short, self.full):
            self.assertEqual(pin_live.summary(data)["eligible"], 77)
            self.assertIn("한글", data["paths"][1])
            self.assertEqual(len(data["paths"]), 100)
            self.assertGreater(
                data["armed"]["plan"]["end"], data["received"]["plan"]["last"]
            )
            paths = [urlsplit(q["path"]) for q in data["traffic"]]
            self.assertEqual(paths[0].path, pin_live.LINKS)
            self.assertTrue(all(p.path == pin_live.CATALOG for p in paths[1:]))
            self.assertNotIn("token", data["armed"]["plan"])
            for i, req in enumerate(data["traffic"]):
                clean = parse_qs(paths[i].query)
                self.assertEqual(
                    set(clean) - {"per_page", "_fields", "orderby"},
                    {"include"} if i else {"slug"},
                )
                self.assertEqual(
                    len(req["rows"]),
                    len(clean["include" if i else "slug"][0].split(",")),
                )
                self.assertEqual(
                    req["bytes"],
                    len(
                        json.dumps(
                            req["rows"], ensure_ascii=False, separators=(",", ":")
                        ).encode()
                    ),
                )
                self.assertLessEqual(req["at"], req["prepared"])
            self.assertEqual(data["stopped"]["notes"], 0)
            self.assertEqual(data["received"]["notes"], 1)

    def test_same_prices_after_380_and_four_lookups(self):
        costs = pin_cost.summary(self.cost)
        self.assertEqual(
            [costs[k]["calls"] for k in pin_cost.WIDTHS], [380, 76, 38, 16, 8, 4]
        )
        for run in (self.short, self.full):
            for key, request in zip(
                ("links", "base", "first", "confirm"), run["traffic"][:4], strict=True
            ):
                self.assertEqual(
                    pin_cost.normalize(request["rows"]),
                    self.cost["groups"][key]["100"]["rows"],
                )
            self.assertEqual(
                sum(q["bytes"] for q in run["traffic"][:4]), costs[100]["body"]
            )

    def test_genuine_confirmation_disagreements(self):
        calls = self.full["traffic"]
        a, b = ({r["id"]: r for r in block["rows"]} for block in calls[2:4])
        ids = [q["id"] for q in self.full["rows"]]
        self.assertEqual({k for k in b if a[k] != b[k]}, set(ids[:3]))
        self.assertEqual(b[ids[0]]["prices"]["price"], "97000")
        self.assertNotEqual(b[ids[1]]["sku"], a[ids[1]]["sku"])
        self.assertNotEqual(b[ids[2]]["permalink"], a[ids[2]]["permalink"])
        self.assertEqual({k for k in a if not a[k]["is_in_stock"]}, set(ids[80:90]))
        self.assertEqual(
            {k for k in a if a[k]["prices"]["price"] == "97000"}, set(ids[90:])
        )

    def test_real_minutes_repeat_only_after_a_higher_price(self):
        d = self.full
        self.assertIsNone(d["timing_override_ms"])
        self.assertEqual(len(d["extra"]), 3)
        sku = d["rows"][50]["sku"]
        prices = [
            next(r["prices"]["price"] for r in c["rows"] if r["sku"] == sku)
            for c in d["traffic"][1:]
        ]
        self.assertEqual(
            prices, ["97000", "94000", "94000", "94000", "97000", "94000", "94000"]
        )
        for j, e in enumerate(d["extra"]):
            self.assertEqual(e["state"]["notes"], int(j == 2))
            if j < 2:
                self.assertGreater(len(e["frames"]), 250)
                self.assertGreater(e["frames"][-1][0], 7500)
            else:
                self.assertNotEqual(d["expected"], d["one"])
                onset = next(t for t, v in e["frames"] if v == "one")
                self.assertGreater(onset, 0)
                self.assertLess(onset, 8000)

    def test_invalid_evidence_must_fail(self):
        for bug in ("cookie", "referrer", "authorization"):
            d = deepcopy(self.full)
            d["traffic"][2][bug] = True
            with self.assertRaises(ValueError):
                pin_live.summary(d)
        d = deepcopy(self.full)
        d["extra"][0]["frames"][10][1] = "one"
        with self.assertRaises(ValueError):
            pin_live.summary(d)
        d = deepcopy(self.cost)
        d["groups"]["confirm"]["5"]["digest"] = "stale"
        with self.assertRaises(ValueError):
            pin_cost.summary(d)

    def test_duration_uses_half_open_followups(self):
        panel = json.loads(pin_span.REPORT.read_bytes())
        results = pin_span.summary(panel)
        self.assertEqual(results["enrolled"], 281266)
        self.assertEqual(
            [results["10@" + str(days)] for days in pin_span.HORIZONS],
            [2245, 9469, 18162, 20009],
        )
        self.assertEqual([results["full@1"], results["full@30"]], [2227, 18753])
        line = [100, 0, 0, 91, 90] + [0] * 115
        self.assertEqual(pin_span.firsts(line, 0, 10), (4, False, True))
        self.assertEqual(pin_span.firsts(line, 0, 20), (120, False, True))
        self.assertEqual(pin_span.firsts([100] * 119 + [90], 0, 10), (119, True, True))
