"""Reproduce paired display results and challenge stage boundaries offline."""

import hashlib
import json
import unittest
from datetime import datetime, timezone
from email.message import EmailMessage

from optional import inbox_evidence as proof
from optional.woo.inbox_transport import check


class InboxEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = proof.run.OUT.read_bytes()
        cls.rows = proof.verify(json.loads(cls.report))

    def test_eight_paths(self):
        self.assertEqual(
            hashlib.sha256(self.report).hexdigest(),
            "900f8facf43e95113a9299740979fda0a8b6ec58ac52202e97847d509204824e",
        )
        self.assertEqual(
            list(proof.summary(self.rows)),
            [
                ("poll", 6, 0, 6, 9, 3457),
                ("often", 15, 0, 15, 19, 3964),
                ("signal", 12, 0, 12, 16, 2806.5),
                ("sync", 15, 1, 16, 20, 3405),
                ("typed", 16, 0, 16, 20, 3107.5),
                ("backup", 20, 0, 20, 26, 3119.5),
                ("direct", 20, 0, 20, 22, 4123),
                ("twice", 20, 0, 20, 30, 1120.5),
            ],
        )
        self.assertEqual(
            sum(
                len(s["samples"]["ticks"])
                for r in self.rows
                for s in r["screens"].values()
            ),
            35776,
        )
        self.assertEqual(sum(len(r["worker"][2] or []) for r in self.rows), 44)

    def test_pair_file_and_ambiguous_frame(self):
        pairs = list(proof.example(self.rows))
        self.assertEqual(pairs, json.loads(proof.EXAMPLE.read_bytes()))
        self.assertEqual(sum(x["eligible"] for x in pairs), 20)
        self.assertIsNone(pairs[0]["b"]["count"])
        self.assertIsNotNone(pairs[0]["b"]["quote"])
        self.assertIsNone(pairs[0]["b"]["show"])
        self.assertLess(pairs[7]["a"]["mail"], 0)
        self.assertLess(pairs[10]["revoked"], 0)
        self.assertFalse(pairs[10]["eligible"])
        self.assertTrue(pairs[-1]["eligible"])
        self.assertIsNone(pairs[-1]["a"]["mail"])
        self.assertEqual(pairs[-1]["b"]["count"], 0)
        self.assertTrue(all(p["a"]["mail"] == p["b"]["mail"] for p in pairs))

    def test_same_plain_message_delays(self):
        self.assertEqual(proof.paired_waits(self.rows, "poll"), (7, 1554, 129))
        self.assertEqual(proof.paired_waits(self.rows, "often"), (17, 492, 127))
        self.assertEqual(proof.paired_waits(self.rows, "signal"), (14, 127, 127))
        with self.assertRaises(ValueError):
            proof.paired_waits(self.rows, "typed")

    def test_trigger_differences(self):
        for r in self.rows:

            def success(k, r=r):
                return r["screens"][k]["score"]["confirmed"]

            self.assertEqual(r["inbox"]["sync"], r["inbox"]["typed"])
            if r["case"] in ("missed", "reopen"):
                self.assertEqual(r["readings"]["sync"]["found_by"], "select")
                self.assertIsNone(r["readings"]["signal"]["read"])
                self.assertTrue(success("sync"))
            if r["case"] == "terms":
                self.assertEqual(
                    [a["total"] for a in r["checks"]["backup"]], [105000, 90000]
                )
                self.assertFalse(success("sync"))
                self.assertTrue(success("backup"))
            if r["case"] == "stop":
                self.assertTrue(all(not x for x in r["inbox"].values()))
                self.assertFalse(r["checks"]["sync"])
                self.assertTrue(r["readings"]["sync"]["read"] > r["revoke"])

    def test_reject_unsubstantiated_claims(self):
        for change in (
            lambda r: r[0]["screens"]["sync"]["score"].update(confirmed=True),
            lambda r: r[0]["unknown"].clear(),
            lambda r: r[0]["screens"]["signal"]["samples"].update(
                states=[[0, "blank"]]
            ),
            lambda r: r[1]["control"][0]["quote"].update(shipping=100),
            lambda r: r[1]["readings"]["typed"]["body"].update(structured=False),
            lambda r: r[2]["readings"]["sync"].update(read=0),
            lambda r: r[3]["worker"][2][0].update(ack=1),
            lambda r: r[4]["readings"]["sync"].update(found_by="idle"),
            lambda r: r[7]["checks"]["backup"][0].update(decision="recorded"),
            lambda r: r[7]["checks"]["backup"][1].update(reason="mail"),
            lambda r: r[9]["inbox"]["sync"].append([2, 90000]),
            lambda r: r[10].update(revoke=None),
            lambda r: r[11].update(orders=1),
            lambda r: r[11].update(unread_tasks=[0, 0]),
            lambda r: r.pop(),
        ):
            data = json.loads(self.report)
            change(data["rows"])
            with (
                self.subTest(line=change.__code__.co_firstlineno),
                self.assertRaises(ValueError),
            ):
                proof.verify(data)

    def test_message_boundaries(self):
        end = 1800000000
        data = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": "Example UTC",
            "sku": "UTC",
            "offers": {
                "@type": "Offer",
                "price": "100000",
                "priceCurrency": "KRW",
                "validThrough": datetime.fromtimestamp(end, tz=timezone.utc).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            },
        }

        def msg(body):
            m = EmailMessage()
            m["From"] = "Offline lab <owner@example.invalid>"
            m["To"] = "buyer0@example.invalid"
            m["Subject"] = "Price drop alert for Example UTC"
            m.set_content(body, subtype="html", charset="utf-8")
            return m.as_bytes()

        base = "<p>Example UTC 100,000 ₩</p>"
        block = '<script type="application/ld+json">' + json.dumps(data) + "</script>"
        self.assertTrue(check(msg(base + block), 0, True, end)["structured"])
        self.assertFalse(check(msg(base), 0, False, end)["structured"])
        for raw, i, extra, t in (
            (msg(base + block), 1, True, end),
            (msg(base + block), 0, True, end + 1),
            (msg(base + block * 2), 0, True, end),
            (msg(base + block.replace("100000", "100001")), 0, True, end),
            (msg(base * 2), 0, False, end),
            (msg(base), 0, True, end),
            (msg(base + "<script>alert(1)</script>"), 0, False, end),
            (b" " * 65537, 0, False, end),
        ):
            with self.assertRaises(ValueError):
                check(raw, i, extra, t)
