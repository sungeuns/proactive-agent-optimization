"""Offline checks of the on-wire evidence, delayed reads and repeated prices."""

import json
import unittest
from copy import deepcopy

from optional import pulse_agent as a


class PulseAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(a.REPORT.read_bytes())
        cls.capture = cls.report["capture"]
        cls.trace = cls.capture["trace"]
        cls.scores = cls.report["results"]
        cls.data = a.board_replay.prepare()

    def test_evidence_offline(self):
        a.verify(self.report)
        calls = [x for lane in self.trace.values() for frame in lane for x in frame]
        self.assertEqual(len(calls), 623)
        self.assertEqual(sum(x[1] for x in calls), 492)
        self.assertEqual(sum(x[2] for x in calls), 131)
        self.assertEqual(sum(x[3] for x in calls), 899808)
        self.assertEqual(
            sum(x[1] for x in calls if x[0] == "tag") * 58,
            sum(x[3] for x in calls if x[0] == "tag"),
        )
        for r in self.scores.values():
            self.assertEqual(r["eligible"], 1340)
            self.assertEqual(r["correct"] + r["wrong_amount"] + r["missed"], 1340)
            e = r["episodes"]
            self.assertEqual(e["immediate"] + e["delayed"] + e["lost"], 130)
        for field in ("<pre>", "BOARD-", "offerwatch.invalid", "offerwatch-delivery"):
            self.assertNotIn(field, a.REPORT.read_text())

    def test_ordinary_html_and_hidden_json(self):
        for name in ("fixed", "fresh"):
            plain = self.trace[name]
            hidden = self.trace[name + "_hidden"]
            self.assertEqual(len(plain), 32)
            for x, y in zip(plain, hidden, strict=True):
                self.assertEqual(len(x), 1)
                self.assertEqual(x[0][:3], y[0][:3])
                self.assertEqual(x[0][4:], y[0][4:])
                if x[0][1]:
                    self.assertLess(x[0][3], y[0][3])
            self.assertEqual(
                self.scores[name]["steps"], self.scores[name + "_hidden"]["steps"]
            )
        self.assertEqual(self.scores["fresh"]["bytes"], 118817)
        self.assertEqual(self.scores["fresh_hidden"]["bytes"], 245454)
        self.assertEqual(self.trace["fresh"], self.trace["bust"])

    def test_fifteen_seconds_inclusive_and_keep_cost_separate(self):
        fixed = self.scores["fixed"]
        self.assertEqual(fixed["observed"], [0] * 32)
        self.assertEqual(fixed["gets"], 1)
        self.assertEqual(fixed["calls"], 32)
        self.assertEqual(fixed["steps"][3][2], 31)
        self.assertEqual(fixed["steps"][4][5], 1)
        self.assertEqual(fixed["false"], 62)
        self.assertEqual(fixed["ignore_freshness"]["false"], 169)
        self.assertEqual(self.scores["cached_marker"]["gets"], 2)
        old = self.scores["cached_board"]
        self.assertEqual((old["calls"], old["gets"], old["mismatched"]), (55, 33, 22))
        self.assertEqual(old["correct"], 62)
        self.assertEqual(old["false"], 0)

    def test_what_is_bound_to_the_marker(self):
        broad = self.data["broad"]["board"]["rows"]
        shipping = self.data["shipping"]["board"]["rows"]
        self.assertEqual(
            sum(r[3] != s[3] for r, s in zip(broad, shipping, strict=True)), 82
        )
        self.assertEqual(
            [r[:3] + r[4:] for r in broad], [r[:3] + r[4:] for r in shipping]
        )
        self.assertNotEqual(a.tag(broad), a.tag(shipping))
        self.assertEqual(a.tag(broad, True), a.tag(shipping, True))
        for k, v in enumerate([999, "NEW", 1, 0, 1]):
            copy = deepcopy(shipping)
            copy[0][k] = v
            self.assertNotEqual(a.tag(shipping), a.tag(copy))
        bad = self.scores["omitted_fee"]
        self.assertEqual(bad["steps"][12][:5], [62, 9, 0, 31, 22])
        self.assertEqual(bad["wrong_amount"], 220)
        self.assertEqual(bad["episodes"]["lost"], 6)

    def test_repeat_tag_does_not_renew_a_board_by_itself(self):
        version = self.scores["version"]
        lease = self.scores["lease"]
        self.assertEqual(self.trace["version"], self.trace["lease"])
        self.assertEqual(version["observed"][6], 0)
        self.assertEqual(version["held"], 15)
        self.assertEqual(lease["held"], 0)
        self.assertEqual(version["episodes"]["lost"], 37)
        self.assertEqual(version["episodes"]["max_seconds"], 30)
        change = self.scores["change"]
        self.assertEqual(self.trace["change"], self.trace["change_bust"])
        self.assertEqual(change["missed"], 310)
        self.assertEqual(change["episodes"]["immediate"], 130)
        self.assertEqual(change["observed"][16], 12)
        self.assertEqual(self.scores["refresh"]["observed"][16], 16)
        for arm, tools, gets, body in [
            ("fresh", 32, 32, 118817),
            ("refresh", 44, 44, 46298),
            ("lease", 42, 38, 23890),
            ("timestamp", 64, 64, 120673),
        ]:
            result = self.scores[arm]
            self.assertEqual(
                (result["calls"], result["gets"], result["bytes"]), (tools, gets, body)
            )
            self.assertEqual(result["exact_board"], 32)
            self.assertEqual(result["episodes"]["immediate"], 130)
            self.assertEqual(result["false"], 0)

    def test_latency_and_non_contiguous_windows(self):
        lagged = self.scores["late"]
        self.assertEqual(lagged["steps"][20][2], 2)
        self.assertEqual(lagged["false"], 99)
        self.assertEqual(lagged["episodes"]["delayed"], 99)
        self.assertEqual(lagged["episodes"]["max_seconds"], 5)
        self.assertEqual(self.scores["half"]["episodes"]["delayed"], 8)
        # A correct match after the first window closes cannot repair that miss.
        episodes = a.delay([{7: 1}, {}, {7: 1}, {7: 1}], [set(), set(), set(), {7}])
        self.assertEqual(
            episodes,
            {
                "immediate": 0,
                "delayed": 1,
                "lost": 1,
                "max_seconds": 5,
                "delay_seconds": 5,
            },
        )

    def test_tamper_detection(self):
        for field, value in enumerate(["tag", 0, True, 1, 0, 4097, "missing"]):
            changed = deepcopy(self.capture)
            changed["trace"]["fresh"][0][0][field] = value
            with self.assertRaises(ValueError):
                a.report(changed)
        changed = deepcopy(self.report)
        changed["results"]["change"]["missed"] = 0
        with self.assertRaises(ValueError):
            a.verify(changed)
