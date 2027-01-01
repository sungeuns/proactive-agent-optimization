"""Check the public deadline experiment without connecting to a store."""

import json
import unittest

from optional import evening_refresh_check as check
from optional.woo.screen import decode


class PublishedDeadline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = check.lab.REFRESH_REPORT.read_bytes()
        cls.report = check.verify(json.loads(cls.raw))

    def test_first_signal_and_equal_traffic(self):
        stats = check.core.summarize(self.report)
        for mode, count in (("bare", 2), ("time", 4), ("api", 4)):
            s = stats[mode]
            self.assertEqual(
                [
                    s[k]
                    for k in (
                        "eligible",
                        "timely",
                        "displays",
                        "public",
                        "private",
                        "carts",
                        "openings",
                        "revisions",
                    )
                ],
                [5, count, count, 8, 30, 8, 8, 0],
            )
        for case in self.report.values():
            paths = case["methods"]
            self.assertEqual(len({v["bytes"] for v in paths.values()}), 1)
            self.assertEqual(paths["api"]["timely"], paths["time"]["timely"])

    def test_missing_shortening_and_extension(self):
        for case, state, due in (
            ("lost_cut", "earlier", 9000),
            ("lost_extend", "later", 14000),
        ):
            paths = self.report[case]["methods"]
            self.assertFalse(paths["bare"]["timely"])
            for key in ("api", "time"):
                self.assertTrue(paths[key]["timely"])
                self.assertEqual(paths[key]["refresh"], state)
                self.assertLess(abs(paths[key]["times"][0] - due), 1000)

    def test_counterexample_and_negative_controls(self):
        for case, target in (
            ("late", "short"),
            ("cap", "above"),
            ("replace", "replaced"),
            ("cancel", "above"),
        ):
            for record in self.report[case]["methods"].values():
                self.assertFalse(record["visible"])
                self.assertEqual(record["state"], target)

    def reject(self, case, mode, mutate):
        data = json.loads(self.raw)
        lane = data["cases"][case]["lanes"][mode]
        mutate(lane, lane["refresh"]["result"])
        with self.assertRaises(ValueError):
            check.verify(data)

    def test_rejects_wrong_end_read_and_earlier_assignment(self):
        for key, value in (("read", 0), ("start", 0), ("end", 0), ("instance", "")):
            self.reject(
                "lost_cut",
                "time",
                lambda l, r, key=key, value=value: r["observation"]["window"].update(
                    {key: value}
                ),
            )
        self.reject("lost_extend", "api", lambda l, r: r.update(next=r["next"] - 5000))

    def test_reject_future_window_and_masked_hint(self):
        self.reject(
            "late",
            "api",
            lambda l, r: r["observation"]["window"].update(
                end=l["checks"][0]["proof"]["end"]
            ),
        )
        self.reject(
            "long",
            "bare",
            lambda l, r: r["observation"].update(window=l["checks"][0]["proof"]),
        )

    def test_rejects_extra_request_unequal_bytes_and_hidden_payload(self):
        self.reject("long", "time", lambda l, r: r["traffic"].append(r["traffic"][0]))
        self.reject("short", "api", lambda l, r: r["traffic"][0].__setitem__(3, 9999))
        self.reject("long", "api", lambda l, r: l.update(private_key="redacted"))

    def test_inconclusive_capture_is_rejected_and_counted_separately(self):
        path = check.lab.REFRESH_REPORT.with_name("evening-refresh-inconclusive.json")
        raw = path.read_bytes()
        data = json.loads(raw)
        self.assertEqual(check.lab.c.compact(data) + b"\n", raw)
        with self.assertRaises(ValueError):
            check.verify(data)
        hits = dict.fromkeys(check.lab.READERS, 0)
        missing = []
        for case, row in data["cases"].items():
            live = check.core.examine(case, row)
            for mode, lane in row["lanes"].items():
                unknown = [
                    ms
                    for ms, state in decode(lane["frames"])
                    if state not in ("blank", "exact")
                ]
                if unknown:
                    missing.append((case, mode, unknown))
                    self.assertEqual(lane["sent"] - row["epoch"] + 3, unknown[0])
                    with self.assertRaises(ValueError):
                        check.score(case, row, mode, live)
                else:
                    hits[mode] += check.score(case, row, mode, live)["timely"]
        self.assertEqual(missing, [("short", "time", [10023])])
        self.assertEqual(hits, {"bare": 2, "time": 3, "api": 4})

    def test_offline_digest_and_shape(self):
        d = json.loads(self.raw)
        self.assertEqual(self.raw, check.lab.c.compact(d) + b"\n")
        d["kit"] = "f" * 64
        with self.assertRaises(ValueError):
            check.verify(d)
        self.assertNotIn(b'"signature"', self.raw)
