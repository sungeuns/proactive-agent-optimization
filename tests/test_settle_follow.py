"""Validate held-out displays, local deadlines and extra files in the downloadable kit."""

import base64
import io
import json
import unittest
import zipfile

from optional import settle_check as audit
from optional import settle_limit as repeat
from optional import settle_mix as mix
from tools import settle_kit, settle_limit, settle_slack


class FollowUp(unittest.TestCase):
    def test_crosscheck_screens(self):
        raw = json.loads(audit.SLACK.read_bytes())
        totals = audit.slack(raw)["total"]
        self.assertEqual(
            [(x["hit"], x["wrong"]) for x in totals.values()], [(1, 7), (6, 2), (6, 2)]
        )
        self.assertEqual(len(raw["batches"][0]["rows"]), 27)
        for change in ("clock", "policy", "until", "request"):
            with self.subTest(change=change), self.assertRaises(ValueError):
                sample = json.loads(audit.SLACK.read_bytes())
                r = sample["batches"][0]["rows"][2]
                if change == "clock":
                    r["server"][2][0] = r["origin"] + 100
                elif change == "until":
                    r["until"] += 1
                elif change == "policy":
                    r["policy"] = "slack"
                else:
                    r["traffic"][2]["panel"] = False
                audit.slack(sample)

    def test_confirm_new_wait_profile(self):
        for width, ms in [
            (30, 0),
            (450, 0),
            (750, 300),
            (1100, 650),
            (1449, 999),
            (1500, 1000),
        ]:
            self.assertEqual(settle_slack.pause(width), ms)
        for width in (False, None, 1.1, -1, 0, 15001):
            with self.assertRaises(ValueError):
                settle_slack.pause(width)

    def test_no_dispatch_after_exclusive_deadline(self):
        p = [200, 50, 100, 55, 55, 165]
        case = mix.Case("x", 1000, 1300, width=600)
        self.assertEqual(mix.trial(case, "slack+guard", p)[1:3], [5, 1300])
        self.assertEqual(repeat.trial(case, p, 0), [2, -1, 0])
        enough = mix.Case("x", 450, 750, width=950)
        self.assertEqual(repeat.trial(enough, p, 0), [5, 850, 11])
        self.assertEqual(repeat.trial(enough, p, 450), [2, -1, 0])
        for reserve in (-1, 0.5, True, None):
            with self.assertRaises(ValueError):
                settle_limit.tick(None, None, reserve=reserve)

    def test_schedule_reconciliation(self):
        data = repeat.project()
        self.assertEqual(json.loads(repeat.OUT.read_bytes()), data)
        self.assertEqual(data["-1"]["late"], 113)
        for reserve in ("0", "350", "410"):
            self.assertEqual(data[reserve]["late"], 0)
            self.assertLess(data[reserve]["requests"], data["-1"]["requests"])
        self.assertEqual(data["0"]["hit"], data["-1"]["hit"])
        self.assertLess(data["410"]["hit"], data["-1"]["hit"])

    def test_embedded_companion_is_standalone_code(self):
        root = settle_kit.ROOT
        body = (root / "docs/settle.ko.html").read_text()
        content = settle_kit.companion()
        self.assertIn(base64.b64encode(content).decode("ascii"), body)
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 4)
            for name in z.namelist():
                group = (
                    ""
                    if name.endswith(".py")
                    else "woocommerce"
                    if name.endswith(".php")
                    else "pilot"
                )
                self.assertEqual(z.read(name), (root / group / name).read_bytes())
