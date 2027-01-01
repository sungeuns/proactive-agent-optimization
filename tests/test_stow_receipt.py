"""Independent loss boundaries for one authorized quote and possible future prices."""

import copy
import unittest
from itertools import product

from optional import stow_receipt as study


class Receipts(unittest.TestCase):
    def test_all_short_traces(self):
        ticks = ((9999, False), (10000, True), (10001, True))
        for path in product(ticks, repeat=5):
            qualifying = [i for i, (x, sent) in enumerate(path) if sent and x <= 10000]
            for policy in study.POLICIES:
                for cut in study.CUTS:
                    actual = study.trace(path, policy, cut)
                    checked = bool(qualifying)
                    displayed = checked and cut != "response"
                    stopped = checked and (
                        policy == "server" or policy == "client" and cut == "none"
                    )
                    horizon = qualifying[0] + 1 if stopped else len(path)
                    repeats = max(0, len(qualifying) - 1)
                    self.assertEqual(actual["sent"], sum(y for _, y in path[:horizon]))
                    self.assertEqual(actual["shown"], int(displayed))
                    self.assertEqual(actual["closed"], int(stopped))
                    self.assertEqual(
                        actual["acks"], int(displayed and policy == "client")
                    )
                    self.assertEqual(
                        actual["accepted"], int(stopped and policy == "client")
                    )
                    self.assertEqual(actual["quotes"], int(checked))
                    self.assertEqual(
                        actual["quiet"], repeats if displayed and not stopped else 0
                    )
                    blocked = repeats if not displayed and not stopped else 0
                    self.assertEqual(actual["blocked"], blocked)
                    self.assertEqual(actual["next_candidate"], int(blocked > 0))

    def test_known_screen_and_timing(self):
        data = study.load()
        self.assertEqual([s["later"] for s in data["shops"].values()], [40, 38])
        self.assertEqual(
            [
                sum(s["gap"][str(i)] for s in data["shops"].values())
                for i in range(1, 6)
            ],
            [34, 3, 10, 19, 12],
        )
        observed = study.lab.load()["shops"][0]
        path = study.paths(observed)["X31"]
        self.assertEqual(
            [(i, x) for i, (x, sent) in enumerate(path, 1) if sent and x <= 10000],
            [(7, 9972), (12, 9972)],
        )

    def test_cuts_never_spend_again(self):
        result = study.totals(study.load())
        for cut, methods in result.items():
            for method, row in methods.items():
                self.assertEqual(row["quotes"], 96)
                self.assertEqual(row["shown"], 0 if cut == "response" else 96)
                self.assertEqual(
                    row["next_candidate"],
                    78 if cut == "response" and method != "server" else 0,
                )
                self.assertEqual(row["sent"], 189 if row["closed"] else 335)
                self.assertEqual(
                    row["quiet"] + row["blocked"], 129 if not row["closed"] else 0
                )
        self.assertEqual(result["receipt"]["client"]["acks"], 96)
        self.assertEqual(result["receipt"]["client"]["accepted"], 0)
        self.assertEqual(result["none"]["client"]["accepted"], 96)
        for mode in ("server", "local"):
            self.assertEqual(result["none"][mode], result["receipt"][mode])

    def test_reject_wrong_personal_quote_or_short_display(self):
        original = study.lab.load()["shops"][0]
        for kind in ("quote", "duration", "issued"):
            modified = copy.deepcopy(original)
            c = next(c for c in modified["cases"] if "fresh" in c["checks"])
            if kind == "quote":
                c["checks"]["fresh"][2][0]["total"] += 1
            elif kind == "duration":
                run = next(v for v in c["screen"]["runs"] if v[0].startswith("fresh."))
                run[3] = run[2] + 499
            else:
                c["request"]["issued"].pop()
            with self.assertRaises(ValueError):
                study.paths(modified)
