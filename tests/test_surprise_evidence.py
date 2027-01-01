"""Disentangle timing information, format, response speed and screen evidence."""

import hashlib
import json
import unittest
from email.message import EmailMessage
from itertools import product

from optional import surprise_evidence as proof
from optional.woo import surprise_trial as run
from optional.woo.surprise_mail import PREFIX, parse


class SurpriseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = run.OUT.read_bytes()
        cls.rows = proof.verify(json.loads(cls.raw))

    def test_balanced_blind_grid(self):
        self.assertEqual(
            hashlib.sha256(self.raw).hexdigest(),
            "cf2cb03ae0d6a04d6bde34361022fa77c8a63194c62078591673c1edcd519731",
        )
        self.assertEqual(
            {(c[1], c[3]) for c in run.GRID}, set(product(range(6), range(1, 5)))
        )
        self.assertEqual(proof.best_direct(), (8, 9))
        self.assertEqual(
            [proof.stats(self.rows[:24], k) for k in run.KEYS],
            [
                [44, 8, 0, 8, 8, 0],
                [146, 24, 1, 23, 23, 0],
                [24, 6, 0, 6, 6, 0],
                [42, 12, 0, 12, 12, 0],
                [60, 24, 0, 24, 24, 0],
                [24, 24, 1, 23, 22, 1],
                [24, 24, 1, 23, 23, 0],
                [32, 24, 0, 24, 24, 0],
            ],
        )
        self.assertTrue(
            all(
                r["lanes"]["text"]["seen"] == r["lanes"]["time"]["seen"]
                for r in self.rows
            )
        )
        self.assertEqual(
            sum(
                s["score"]["counts"]["samples"]
                for r in self.rows
                for s in r["screens"].values()
            ),
            81880,
        )
        self.assertEqual(sum(len(r["worker"][2] or []) for r in self.rows), 62)

    def test_order_reversal(self):
        self.assertEqual(
            hashlib.sha256(run.CROSS_OUT.read_bytes()).hexdigest(),
            "1fcdc94293ec2485f76bdba1530fca01f53e4038ec291cc44810e8d7ac97d964",
        )
        data = json.loads(run.CROSS_OUT.read_bytes())
        follow = proof.verify(data, cross=True)
        self.assertEqual(len(follow), 8)
        self.assertEqual(sorted(r["case"][3] for r in follow), [1, 1, 2, 2, 3, 3, 4, 4])
        for a, b in proof.crossover(self.rows, follow):
            self.assertLess(a, 0)
            self.assertGreater(b, 0)
        data["rows"][0]["typed"] ^= 1
        with self.assertRaises(ValueError):
            proof.verify(data, cross=True)

    def test_export_for_delay_diagnosis(self):
        for name, source in (("grid", self.rows[:24]), ("exceptions", self.rows[24:])):
            path = run.ROOT / "examples/surprise" / (name + ".json")
            records = json.loads(path.read_bytes())
            self.assertEqual(records, list(map(proof.pair, source)))
            for row in records:
                self.assertEqual(
                    set(row), {"id", "eligible", "end", "revoked", "a", "b"}
                )
                for k in ("a", "b"):
                    self.assertTrue(
                        all(
                            x is None or type(x) in (int, bool) for x in row[k].values()
                        )
                    )
        self.assertEqual(records[-1]["b"]["count"], 1)
        self.assertIsNone(records[-1]["b"]["read"])
        self.assertLess(records[5]["revoked"], 0)

    def test_exceptions(self):
        faults = self.rows[24:]
        self.assertEqual(sum(map(proof.eligible, faults)), 6)
        self.assertEqual(
            [proof.stats(faults, k)[4] for k in run.KEYS], [4, 6, 1, 2, 4, 2, 2, 3]
        )
        for r in self.rows:
            if r["case"][0] in ("never", "revoked"):
                self.assertFalse(any(a["receipts"] for a in r["lanes"].values()))
            for k, v in r["lanes"].items():
                if k not in ("dense", "repeat"):
                    self.assertLessEqual(len(v["checks"]), 2)
        late = faults[-2]["lanes"]
        self.assertEqual([q["slot"] for q in late["blend"]["checks"]], [4, 6])
        self.assertEqual(late["text"]["checks"][0]["slot"], 9)
        self.assertEqual(late["text"]["receipts"], [[2, 90000]])
        self.assertEqual(late["blend"]["receipts"], [])

    def test_order_and_evidence_tamper(self):
        for change in (
            lambda r: r[0]["readings"]["text"].update(hint=0),
            lambda r: r[0]["lanes"]["once"].update(seen=0),
            lambda r: r[0]["worker"][2][0].update(ack=100),
            lambda r: r[0]["lanes"]["dense"]["checks"][0].update(slot=3),
            lambda r: r[0]["lanes"]["retry"]["receipts"].clear(),
            lambda r: r[1]["controls"][2]["quote"].update(discount=0),
            lambda r: r[2]["screens"]["text"]["samples"].update(states=[[0, "blank"]]),
            lambda r: r[3]["lanes"]["text"]["checks"][0].update(decision="recorded"),
            lambda r: r[16]["screens"]["text"]["score"].update(confirmed=True),
            lambda r: r[24].update(orders=1),
            lambda r: r[29].update(revoked=None),
            lambda r: r[30]["lanes"]["blend"]["checks"].pop(),
            lambda r: r[31].update(remaining=[0, 0]),
        ):
            records = json.loads(self.raw)["rows"]
            change(records)
            for i, r in enumerate(records):
                if r != self.rows[i]:
                    with self.subTest(n=i), self.assertRaises(ValueError):
                        proof.verify_row(r, i, run.PLAN[i], (i + i // 6) % 2)
                    break
            else:
                self.fail("Unchanged control")

    def test_no_early_use(self):
        self.assertFalse(run.due("text", 3, [], None, None))
        self.assertTrue(run.due("blend", 4, [], None, None))
        self.assertFalse(run.due("blend", 4, [], 3, 7))
        self.assertTrue(run.due("text", 6, [], 6, 3))
        self.assertFalse(run.due("time", 4, [], 3, 7))
        self.assertFalse(run.due("blend", 9, [4, 6], 8, 9))

    def test_mail_controls(self):
        def message(value):
            msg = EmailMessage()
            msg["Subject"] = "Price drop alert for Example UTC"
            msg["To"] = "buyer0@example.invalid"
            msg["From"] = "Offline lab <owner@example.invalid>"
            msg.set_content(
                "<div>Example UTC 100,000₩</div><p>" + PREFIX + value + "</p>",
                subtype="html",
                charset="utf-8",
            )
            return msg.as_bytes()

        t = "2027-01-01T00:00:00Z"
        node = f'<time datetime="{t}">{t}</time>'
        self.assertEqual(parse(message(t), 0, False), parse(message(node), 0, True))
        for value in (
            node.replace("2027", "2028", 1),
            node + node,
            t,
            node + "<script>bad</script>",
        ):
            with self.assertRaises(ValueError):
                parse(message(value), 0, True)
