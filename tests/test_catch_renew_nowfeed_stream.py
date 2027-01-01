"""Recoverability, expired-cart and reader controls on the browser replay."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_nowfeed_bridge as bridge
from optional import catch_renew_nowfeed_stream as stream


class Recovery(unittest.TestCase):
    def test_disconnects_and_outcomes(self):
        data = stream.frozen()
        stats = stream.score(data)
        self.assertEqual(
            stream.summary(data),
            {
                "clean": [51, 0, 0, 30, 0, 30, 0, 0, 0],
                "live": [41, 10, 0, 24, 0, 24, 0, 0, 0],
                "fast": [51, 10, 10, 30, 0, 30, 0, 0, 0],
                "slow": [51, 10, 11, 30, 6, 24, 0, 0, 0],
            },
        )
        self.assertEqual(stats["fast"]["hits"], stats["clean"]["hits"])
        self.assertEqual(stats["live"]["hits"], stats["slow"]["hits"])
        self.assertEqual(stats["slow"]["old"], [9, 22, 39, 60, 74, 105])
        self.assertEqual(
            sorted(set(stats["fast"]["hits"]) - set(stats["live"]["hits"])),
            stats["slow"]["old"],
        )
        for name, a in stats.items():
            self.assertFalse(a["missing"] or a["expired"])
            self.assertTrue(all(0 <= v < 400 for v in a["elapsed"]))
            for retry in a["retry"]:
                self.assertTrue(
                    600 <= retry < 960 if name == "slow" else 100 <= retry < 480
                )

    def test_independent_proof_of_observation(self):
        # Derive valid ordinals from actual seller responses, without using pulse.choose.
        rows = stream.d.frozen()["trial"]
        amounts = [json.loads(r["source"])["quote"]["basket_minor"] for r in rows]
        data = stream.frozen()
        alerts = {
            r["published"]["rev"]: i
            for i, r in enumerate(rows)
            if i and amounts[i - 1] > 280000 >= amounts[i]
        }
        self.assertEqual(len(alerts), 30)
        for arm in ("clean", "fast", "live", "slow"):
            events = [e for e in data["events"] if e["name"] == arm and "value" in e]
            self.assertEqual(len(events), len({e["id"] for e in events}))
            for e in events:
                t = alerts[int(e["id"])]
                self.assertLessEqual(data["slots"][t], e["at"])
                self.assertLess(e["ack"], data["slots"][t] + 400)
                self.assertEqual(e["value"], amounts[t])
        self.assertEqual(len(data["requests"]), 228)

    def test_genuine_resume_requires_previous_id_and_matching_history(self):
        for field, bad in (("last", "0"), ("pending", [])):
            data = stream.frozen()
            entry = next(r for r in data["record"] if r["name"] == "fast" and r["last"])
            entry[field] = bad
            with self.assertRaises(ValueError):
                stream.score(data)

    def test_wrong_total_and_deadline_are_not_successes(self):
        data = stream.frozen()
        e = next(
            r for r in data["events"] if r["name"] == "fast" and r["why"] == "visible"
        )
        e["value"] += 1
        self.assertEqual(stream.score(data)["fast"]["wrong"], [3])
        e["value"] -= 1
        e["ack"] = data["slots"][3] + 400
        self.assertEqual(stream.score(data)["fast"]["late"], [3])

    def test_compiled_package_reader_paths(self):
        data = json.loads(bridge.DATA.read_bytes())
        report = bridge.check(data)
        self.assertEqual(
            [report[k] for k in ("articles", "changes", "candidates", "reader_runs")],
            [104, 51, 30, 62],
        )
        damaged = deepcopy(data)
        damaged["runs"][1]["hermes"]["links"] = data["runs"][0]["blog"]["links"]
        with self.assertRaises(ValueError):
            bridge.check(damaged)
