"""Count durable display flags separately from true visible screens."""

import unittest

from optional import catch_renew_feedresume as lab
from optional import catch_renew_feedresume_restart as r


class Screen(unittest.TestCase):
    def test_profile_reopen(self):
        data = r.frozen()
        self.assertEqual(len(data["runs"]), 36)
        self.assertEqual(
            r.summary(data),
            {
                "write": [16, 10, [10, 0, 0, 0], [4, 0, 0, 0], [10, 0, 0, 0]],
                "paint": [16, 16, [16, 6, 0, 0], [16, 0, 0, 0], [16, 6, 0, 0]],
                "finish": [16, 16, [16, 6, 0, 0], [16, 0, 0, 0], [16, 0, 0, 0]],
            },
        )
        for before, after in data["runs"]:
            self.assertEqual(before["state"]["kept"], after["state"]["was"])
            self.assertEqual(
                before["state"]["kept"]["after"] > 0, before["phase"] == "finish"
            )
            self.assertLessEqual(before["end"], after["start"])

    def test_absent_marker_and_deadline(self):
        data = r.frozen()
        data["runs"][0][1]["state"]["was"]["before"] = 0
        with self.assertRaises(ValueError):
            r.score(data)
        data = r.frozen()
        # Shift the final launch after an exactly-on-deadline first render.
        v, following = data["runs"][-1]
        v["state"]["ack"] = v["end"] = v["start"] + 2000
        for key in ("start", "end"):
            following[key] += 2000
        for key in ("ready", "ack"):
            following["state"][key] += 2000
        self.assertEqual(r.score(data)["finish"]["arms"]["memory"]["late"], 1)

    def test_recovered_offer_does_not_replace_expired_window(self):
        s = lab.score(lab.frozen())
        self.assertEqual(
            (len(s["opportunities"]), len(s["available"]), s["blocked"]), (40, 31, 3)
        )
        self.assertEqual(set(s["stats"]["screen"]["hits"]), set(s["available"]))
        self.assertEqual(len(s["stats"]["equal"]["duplicate"]), 2)
        self.assertEqual(len(s["stats"]["equal"]["hits"]), 29)

    def test_invalid_completion_and_observer(self):
        data = lab.frozen()
        data["trials"][0]["lost"]["code"] = 0
        with self.assertRaises(ValueError):
            lab.score(data)
        data = lab.frozen()
        trial = next(
            a for a in data["trials"] if a["cut"] == "painted" and a["route"] == "same"
        )
        trial["back"]["view"]["repeats"] = []
        with self.assertRaises(ValueError):
            lab.score(data)
