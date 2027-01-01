"""Validate strict processing windows, messages and measured display outcomes."""

import json
from copy import deepcopy
from unittest import TestCase

from optional import catch_renew_margin as lab
from optional import catch_renew_margin_live as live


def sample():
    return {
        "v": 1,
        "at": 100,
        "items": [
            [10, "CL-01", 120000, 95000, 5000, True, 95000, 99, 103],
            [11, "CL-02", 120000, 92000, 5000, True, 92000, 98, 110],
        ],
        "next": None,
        "more": False,
    }


class TestMargins(TestCase):
    def setUp(self):
        self.watch = {10: ("CL-01", 100000)}

    def test_window_is_per_item_and_exclusive(self):
        for kind, threshold in [
            ("expires", 0),
            ("guard", 550),
            ("time", 550),
            ("strict", 2000),
            ("ready", 550),
        ]:
            data = live.frame(kind, 2, sample())
            limit = 103000 - threshold
            self.assertTrue(live.matches(kind, data, 2, self.watch, limit - 1))
            self.assertFalse(live.matches(kind, data, 2, self.watch, limit))
            self.assertTrue(live.matches(kind, data, 2, {11: ("CL-02", 97000)}, limit))
            for local in ({}, {10: ("CL-02", 100000)}, {10: ("CL-01", 99999)}):
                self.assertFalse(live.matches(kind, data, 2, local, 100000))

    def test_first_sale_expires_while_queued(self):
        for kind in ("html", "json", "seller", "expires", "time", "guard"):
            for sent in (102999, 103000):
                msg = live.frame(kind, 2, sample(), sent)
                expected = kind in ("html", "json") or (
                    kind == "seller" and sent < 103000
                )
                self.assertEqual(
                    live.matches(kind, msg, 2, self.watch, 103001), expected
                )

    def test_refuse_noncanonical_hints(self):
        for kind in ("time", "guard"):
            msg = live.frame(kind, 2, sample())
            for bad in [
                msg[:-1],
                msg.replace(b"id: 2", b"id: 4"),
                msg.replace(b"1970-01", b"1970-13"),
                msg.replace(b"CL-01", b"CL<01"),
                msg.replace(b"00:01:43Z", b"00:01:43", 1),
                msg.replace(b"100000", b"0"),
                msg.replace(b"1970-01-01", b"1970-1-1"),
                msg * 700,
            ]:
                with (
                    self.subTest(kind=kind, bad=bad[:100]),
                    self.assertRaises(ValueError),
                ):
                    live.matches(kind, bad, 2, self.watch, 100000)

    def test_stock_withdrawal(self):
        p = sample()
        p["items"][0][5] = False
        for k in live.KINDS:
            self.assertFalse(
                live.matches(k, live.frame(k, 2, p), 2, self.watch, 100000)
            )

    def test_evidence_is_reconstructed(self):
        result = lab.digest()
        self.assertEqual(result, json.loads(lab.OUT.read_bytes()))
        self.assertEqual(
            [result["pooled"][k]["shown"] for k in live.KINDS],
            [2, 2, 4, 8, 12, 12, 10],
        )
        self.assertEqual(sum(v["shown"] for v in result["controls"].values()), 0)
        self.assertEqual(sum(v["trials"] for v in result["controls"].values()), 35)
        self.assertEqual({v["resume_gets"] for v in result["pooled"].values()}, {24})
        self.assertEqual({v["resume_gets"] for v in result["ready"].values()}, {18})
        for row in result["runs"]["first"] + result["runs"]["repeat"]:
            scores = row["results"]
            for a, b in (("html", "json"), ("time", "guard")):
                self.assertEqual(scores[a]["shown"], scores[b]["shown"])
                self.assertEqual(scores[a]["trigger"], scores[b]["trigger"])
            self.assertEqual(scores["strict"]["shown"], row["case"] != "single")

    def test_corrupt_evidence_fails_offline(self):
        data = lab.raw("first")
        for key in ("received", "trigger", "events", "frames", "saved"):
            copy = deepcopy(data)
            row = copy["rows"][0]
            log = row["logs"]["guard"]
            if key == "events":
                log["events"][0][2] = True
            elif key == "frames":
                for frame in row["frames"]:
                    frame[1 + live.KINDS.index("guard")] = "blank"
                # A screen miss is valid evidence. It must change the tally.
                self.assertFalse(
                    lab.audit("first", copy)[0]["results"]["guard"]["shown"]
                )
                continue
            else:
                log[key] = -1
            with self.assertRaises(ValueError):
                lab.audit("first", copy)

    def test_connect_when_ready_reads_the_actual_head(self):
        for row in lab.audit("ready", lab.raw("ready")):
            if row["case"] in ("retract", "reprice"):
                results = row["results"]
                self.assertEqual(results["guard"]["trigger"], 2)
                self.assertEqual(results["ready"]["trigger"], 4)
                self.assertFalse(results["guard"]["shown"])
                self.assertTrue(results["ready"]["shown"])

    def test_earlier_price_is_counted_separately_from_target(self):
        rows = lab.audit("ready", lab.raw("ready"))
        self.assertEqual(
            [v["shown"] for v in lab.summary(rows, paired=False).values()],
            [3, 4, 7, 4, 7, 8, 9],
        )
        earlier = [
            r["results"]["direct"]
            for r in rows
            if "before_edit" in r["results"]["direct"]
        ]
        self.assertEqual(len(earlier), 4)
        self.assertEqual(sum(offer["before_edit"] for offer in earlier), 2)
        self.assertEqual(sum(offer["before_publish"] for offer in earlier), 4)
        for offer in earlier:
            self.assertFalse(offer["shown"])
            self.assertEqual(offer["stale_pixels"] > 0, not offer["before_edit"])
