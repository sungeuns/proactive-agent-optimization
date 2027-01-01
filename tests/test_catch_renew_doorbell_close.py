"""Verify lab-only extension packaging and the observed display/expiry tradeoff."""

import copy
import io
import unittest
import zipfile

from optional import catch_renew_doorbell_close as lab
from optional import catch_renew_doorbell_kit as kit


class Closure(unittest.TestCase):
    def test_measured(self):
        d = lab.verified()
        self.assertEqual(
            lab.summary(d),
            {
                "trials": 17,
                "frames": 1921,
                "timely": 10,
                "stale": 4,
                "both": 8,
                "unknown": 0,
            },
        )
        for x in d["samples"][:12]:
            result = lab.web.pixels(x["frames"])
            self.assertEqual(
                bool(result["after"]), not x["backup"] and x["scene"] != "clear"
            )
            self.assertEqual(result["timely"], x["scene"] != "queue")

    def test_stress(self):
        trials = lab.stress()
        for k, outcome in [(120, [12, 8, 4]), (420, [8, 4, 4]), ("slice", [12, 0, 12])]:
            values = lab.summary(trials[k])
            self.assertEqual([values[s] for s in ("timely", "stale", "both")], outcome)

    def test_no_cross_run(self):
        d = lab.verified()
        for invalid in (
            {"reason": "timer"},
            {"active": 1},
            {"html": False},
            {"fired": 0},
            {"removed": False},
            {"recovered": False},
        ):
            altered = copy.deepcopy(d)
            altered["samples"][1].update(invalid)
            with self.assertRaises(ValueError):
                lab.audit(altered)

    def test_shortcut_not_accepted(self):
        d = lab.stress()["slice"]
        d["samples"][6]["stall"][2] = 40
        with self.assertRaises(ValueError):
            lab.audit(d, "slice")

    def test_unpacked_contents(self):
        d = kit.content()
        raw = kit.bundle(d)
        self.assertEqual(kit.page(d, raw), kit.PAGE.read_bytes())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertNotIn(b"href=", z.read("실습.html"))
            self.assertNotIn(b"w.busy", z.read("extension/worker.js"))
            for path, digest in lab.verified()["files"].items():
                self.assertEqual(lab.sha(z.read("extension/" + path)), digest)
