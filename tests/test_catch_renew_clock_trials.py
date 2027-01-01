"""Checks on real cart records, paired screens, the template and the three timings."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_clock as lab
from optional import catch_renew_clock_speed as speed
from optional import catch_renew_clock_template as template
from tools import offerwatch_renew_clock_page as page


class ClockStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.first = lab.load("first")
        cls.scores = lab.compute()

    def test_report_and_crossovers(self):
        self.assertEqual(self.scores, json.loads(lab.OUT.read_bytes()))
        self.assertEqual(self.scores["paired"]["json"], {"yes-yes": 104, "no-no": 40})
        self.assertEqual(self.scores["paired"]["history"]["yes-no"], 8)
        for group, expected in zip(lab.plan.GROUPS, [20, 24, 24, 36] * 2, strict=True):
            row = self.scores["summary"]["main"][lab.name(*group)]
            self.assertEqual(
                (row["eligible"], row["shown"], row["sustained"]),
                (36, expected, expected),
            )
        for rows in self.scores["summary"].values():
            for r in rows.values():
                self.assertEqual(r["shown"], r["sustained"])
                self.assertEqual(r["shown"], r["sent"])
                self.assertNotIn("lateFrames", r)
        self.assertEqual(
            sum(
                x["shown"]
                for rows in self.scores["summary"].values()
                for x in rows.values()
            ),
            344,
        )

    def test_earlier_deadline_sometimes_competes_with_history(self):
        for run in self.scores["records"]:
            for fmt in ("json", "html"):
                sets = [
                    set(run["624"][lab.name(fmt, d, h)]["visible"])
                    for d in (False, True)
                    for h in (False, True)
                ]
                self.assertEqual(
                    sets,
                    [
                        {"OW-A", "OW-C"},
                        {"OW-A"},
                        {"OW-A", "OW-C"},
                        {"OW-A", "OW-B", "OW-C"},
                    ],
                )

    def test_unreadable_sample_is_not_first_or_last_evidence(self):
        unknown = []
        for c in lab.load("repeat")["cases"]:
            frames = c["frames"]
            for i, f in enumerate(frames):
                for j, (_, k) in enumerate(f):
                    if k == "unknown":
                        unknown.append(
                            (c["scene"], frames[i - 1][j][1], frames[i + 1][j][1])
                        )
        self.assertEqual(unknown, [("642", "blank", "OW-A/99000")])

    def test_falsified_quote_screen_or_consent_rejected(self):
        for field in ["bill", "screen", "intent", "end", "timing", "image", "missing"]:
            s = deepcopy(self.first)
            record = s["cases"][0]
            if field == "bill":
                record["proof"]["OW-A"][2]["bill"]["total"] -= 1
            if field == "screen":
                record["frames"][100][0][1] = "OW-G/99000"
            if field == "intent":
                record["lanes"][0]["pending"].append("OW-G")
            if field == "end":
                record["sale"]["catalog"]["OW-A"]["until"] += 1
            if field == "timing":
                record["lanes"][0]["withdrawn"] = 0
            if field == "image":
                del s["images"]["blank"]
            if field == "missing":
                s["metrics"].pop()
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.audit(s, False)

    def test_price_in_related_card_is_not_the_main_offer(self):
        sku, raw = next(speed.inputs())
        nested = '<section class="related products"><ul class="products"><li class="product"><span class="price">1,234</span></li></ul></section>'
        body = raw.decode().replace("</div>", nested + "</div>")
        self.assertEqual(page.Page(body).related, 1)
        self.assertIn("마감 일치", page.inspect_page(body, sku))
        for altered in [
            body.replace("related products", "mystery"),
            body.replace('class="price">1,234', 'class="sku">ABC'),
            body.replace(
                'class="price">1,234',
                'class="price">1,234<span class="sku">OW-C</span>',
            ),
        ]:
            with self.assertRaises(ValueError):
                page.inspect_page(altered, sku)

    def test_timed_files_are_replayable(self):
        self.assertEqual(
            lab.digest(template.OUT.read_bytes()),
            "302994ecfbfd845f31495cf33cb9a8937b357e2c8142192576c851e78657dc9c",
        )
        doc = json.loads(template.OUT.read_bytes())
        self.assertEqual(doc["sources"], template.sources())
        self.assertEqual(len(doc["doc"]["rows"]), 16)
        for _, timed, n, _, _, result in doc["doc"]["rows"]:
            self.assertEqual(n, 4)
            self.assertIn("마감 일치" if timed else "Offer에만", result)
        self.assertEqual(
            lab.digest(speed.OUT.read_bytes()),
            "17cbcfbcf5087a00eba0a2325bfcb28f40f14f5ed3c1fdb26a9d09bbe72f8f20",
        )
        self.assertEqual(
            set(speed.verify(json.loads(speed.OUT.read_bytes()))),
            {"batch", "loop", "single"},
        )
        for j, (key, source) in enumerate(speed.inputs()):
            self.assertIn(
                "마감 일치" if not j % 2 else "Offer에만",
                page.inspect_page(source.decode(), key),
            )
