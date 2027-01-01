"""Check the grocery preview comparison without live retailer requests."""

import json
import unittest
from datetime import date, timedelta

from optional import catch_renew_firstlook_grocery as study

DAY = date(2026, 12, 21)
EXAMPLE = study.Offer(
    "A", "", "200 g", DAY, DAY + timedelta(days=6), 199, 215, "", "Items"
)


def source(**fields):
    row = {
        "name": "A",
        "store": "Kaufland",
        "brand": None,
        "unit": "200 g",
        "price_eur": 1.99,
        "old_price_eur": 2.15,
        "valid_from": "2026-12-21",
        "valid_to": "2026-12-27",
        "category": "Items",
        "note": None,
        **fields,
    }
    return json.dumps(
        {
            "offers": [row],
            "status": {"Kaufland": "ok, 1 offers"},
            "generated": "2026-12-20 22:00",
        }
    ).encode()


class FirstLookGrocery(unittest.TestCase):
    def test_same_amount_changes_condition(self):
        for changed in (
            {"old": 220},
            {"category": "B"},
            {"note": study.CARD},
            {"end": DAY},
        ):
            result = study.compare([EXAMPLE], [EXAMPLE._replace(**changed)], DAY)
            self.assertEqual(result["follow"]["all"]["termsChanged"], 1)
            self.assertEqual(result["traceBack"]["all"]["termsChanged"], 1)
            self.assertEqual(result["sameFactsWithIDsMax"], 0)
        result = study.compare([EXAMPLE], [EXAMPLE._replace(price=188)], DAY)
        self.assertEqual(result["traceBack"]["all"]["priceChanged"], 1)

    def test_duplicate_survivors_and_missing_titles(self):
        blank = EXAMPLE._replace(name="")
        rows = study.compare([EXAMPLE, EXAMPLE, blank], [EXAMPLE, blank, blank], DAY)
        self.assertEqual(rows["morning"]["empty"], 2)
        self.assertEqual(rows["preview"]["duplicateRows"], 2)
        self.assertEqual(rows["preview"]["unique"], 0)
        self.assertEqual(rows["traceBack"]["all"]["ambiguous"], 1)
        self.assertEqual(rows["extraWithIDsMax"], 2)
        self.assertEqual(rows["sameFactsWithIDsMax"], 2)

    def test_volume_brand_and_launch_date(self):
        before = [
            EXAMPLE,
            EXAMPLE._replace(name="B", begin=DAY - timedelta(days=1)),
            EXAMPLE._replace(name="C", begin=DAY + timedelta(days=1)),
        ]
        after = [EXAMPLE._replace(unit="400 g"), EXAMPLE._replace(brand="Maker")]
        result = study.compare(before, after, DAY)
        self.assertEqual(result["preview"]["earlier"], 1)
        self.assertEqual(result["preview"]["later"], 1)
        self.assertEqual(result["follow"]["all"]["unseen"], 1)
        self.assertEqual(result["traceBack"]["all"]["unseen"], 2)

    def test_explicit_card_and_conservative_offer(self):
        candidates = [
            EXAMPLE,
            EXAMPLE._replace(name="B", unit=""),
            EXAMPLE._replace(name="C", note=study.CARD + ", deal"),
            EXAMPLE._replace(name="D", note="optional"),
            EXAMPLE._replace(name="E", old=190),
            EXAMPLE._replace(name="F", old=None),
        ]
        report = study.compare(candidates, candidates, DAY)
        self.assertEqual(
            [
                report["follow"][k]["exact"]
                for k in ("all", "card", "simple", "unitSimple")
            ],
            [6, 1, 2, 1],
        )

    def test_text_rehearsal_and_partial_sources(self):
        header = "Generated: 2026-12-20 22:00 (Europe/Sofia)\n## Kaufland (1 food offers)\n### Items\n"
        line = "- A | 1.99 € (преди 2.15 €) | 200 g | 2026-12-21 - 2026-12-27"
        t, bad, full = study.from_json(source())
        self.assertEqual((bad, full), (0, [EXAMPLE]))
        foods = study.from_text((header + line + "\n## Next\n" + line).encode(), t)
        self.assertEqual(foods, full)
        card = study.from_text((header + line + " | " + study.CARD).encode(), t)
        self.assertEqual(card, [EXAMPLE._replace(note=study.CARD)])
        for badtext in (
            header,
            header + line + " | A | B",
            header + line.replace("1.99", "1.999"),
        ):
            with self.assertRaises(ValueError):
                study.from_text(badtext.encode(), t)
        self.assertEqual(
            study.compare_inputs(foods, full + full, full, DAY)["textOnly"], 1
        )
        self.assertEqual(study.compare_inputs(card, full, full, DAY)["jsonOnly"], 1)

    def test_corrupt_offers(self):
        self.assertEqual(study.from_json(source(price_eur=2))[2][0].price, 200)
        for changed in (
            {"price_eur": 1.999},
            {"price_eur": False},
            {"old_price_eur": 0},
            {"price_eur": None},
            {"valid_from": "bad"},
            {"valid_to": "2026-12-19"},
        ):
            self.assertEqual(study.from_json(source(**changed))[1:], (1, []))
        with self.assertRaises(ValueError):
            study.from_json(source(store="Another"))

    def test_frozen_inputs_and_accounting(self):
        doc = study.frozen()
        weeks = doc["weeks"]
        self.assertEqual([d["sameMorningFood"]["both"] for d in weeks], [241, 215])
        self.assertEqual(sum(d["all"]["extraWithIDsMax"] for d in weeks), 359)
        self.assertEqual(sum(d["all"]["follow"]["card"]["exact"] for d in weeks), 184)
        for path in (
            ("all", "morning", "unique"),
            ("all", "extraWithIDsMax"),
            ("food", "traceBack", "all", "exact"),
            ("sameMorningFood", "neither"),
            ("food", "morning", "duplicateRows"),
        ):
            current = study.frozen()
            leaf = current["weeks"][0]
            for step in path[:-1]:
                leaf = leaf[step]
            leaf[path[-1]] += 1
            with self.assertRaises(ValueError):
                study.check(current)
