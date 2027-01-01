"""Only archived HTML and measurements. No network, PHP or GUI dependencies."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_card as audit


def original(width=380):
    return json.loads(
        (audit.shelf.DATA / f"catch-renew-card-{width}.json").read_bytes()
    )


class Publication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.trial = original()

    def test_four_sources_have_two_independent_content_factors(self):
        for phase in range(2):
            pages = {}
            for name in audit.MODES:
                raw = self.trial["reads"][name][phase * 6][3]
                kind, rows = audit.page(raw)
                self.assertEqual(kind, name)
                self.assertEqual(len(rows), 8)
                pages[name] = rows
            self.assertEqual(pages["plain"], pages["linked"])
            self.assertEqual(pages["past"], pages["both"])
            self.assertEqual(
                [r[:3] for r in pages["plain"]], [r[:3] for r in pages["past"]]
            )
            self.assertTrue(all(r[3:] == [None, None] for r in pages["plain"]))
            self.assertEqual(sum(r[3:] == [0, 0] for r in pages["both"]), 3)
            self.assertEqual(sum(r[4] == 120000 for r in pages["both"]), 5)

    def test_mismatch_is_detected_in_either_representation(self):
        raw = self.trial["reads"]["both"][0][3]
        for src, dst in (
            ("95000 KRW", "95001 KRW"),
            ('"price":95000', '"price":95001'),
            ('"priceCurrency":"KRW"', '"priceCurrency":"USD"'),
            ('"sku":"WX-101"', '"sku":"WX-102"'),
            ('"@type":"Offer"', '"@type":"Product"'),
            ('"name":"Observed"', '"name":"Start"'),
            ('"value":120000', '"value":true'),
            ('"price":95000', '"price":1,"price":95000'),
            ("Regular 0 0", "Regular 1 0"),
            ("<article>", "<article hidden='hidden'>"),
            ("<h2>WX-101</h2>", "<h2>WX-102</h2>"),
            ("<article>", "<!DOCTYPE article><article>"),
            ("</article>", "</article><script>noop()</script>"),
        ):
            with self.subTest(src=src, dst=dst):
                self.assertIn(src, raw)
                with self.assertRaises(ValueError):
                    audit.page(raw.replace(src, dst, 1))

    def test_mixed_formats_extra_rows_and_missing_values(self):
        plain = self.trial["reads"]["plain"][0][3].splitlines()
        for kind in ("linked", "past", "both"):
            lines = self.trial["reads"][kind][0][3].splitlines()
            lines[1] = plain[1]
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                audit.page("\n".join(lines))
        for wrong in [plain[:-1], plain + plain[-1:], plain[:1] + plain[1:][::-1]]:
            with self.assertRaises(ValueError):
                audit.page("\n".join(wrong))

    def test_consistent_copies_still_need_real_observation(self):
        case = self.trial["cases"][0]
        since = self.trial["records"]["both"][0][2]["since"]
        _, start, _, html = self.trial["reads"]["both"][0]
        for value in (95000, 120000, case["stamp"], case["current"][0][4]):
            altered = html.replace(str(value), str(value + 1))
            self.assertEqual(audit.page(altered)[0], "both")
            with self.subTest(value=value), self.assertRaises(ValueError):
                audit.replay(altered, "both", case, since, start)


class IndependentReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = audit.verify()

    def test_same_prices_and_checks_effects_counted_per_width(self):
        for trial in self.results.values():
            self.assertEqual(
                (trial["catalog_opportunities"], trial["catalog_controls"]), (10, 6)
            )
            self.assertEqual((trial["public_reads"], trial["quote_http"]), (8, 40))
            self.assertEqual((trial["php"], trial["callbacks"]), (40, 120))
            self.assertEqual((trial["orders"], trial["sessions"]), (0, 0))
            for name, score in trial["by_mode"].items():
                with self.subTest(width=trial["width"], mode=name):
                    self.assertEqual(score["checks"], 10)
                    self.assertEqual(score["unconfirmed"], 0)
                    self.assertEqual(
                        score["hit"], 6 if name in ("plain", "linked") else 10
                    )
                    self.assertEqual(
                        score["outside"], 4 if name in ("plain", "linked") else 0
                    )
                    self.assertEqual(score["opportunities"], 10)
                    self.assertEqual(score["miss"] + score["hit"], 10)
                    self.assertEqual(score["visible"] + score["unconfirmed"], 10)
                    self.assertEqual(score["visible"], score["hit"] + score["outside"])
                    self.assertEqual(
                        score["registered_hit"],
                        6 if name in ("plain", "linked") else 10,
                    )
                    self.assertEqual(
                        score["html_bytes"],
                        sum(p["html_bytes"] for p in score["phases"]),
                    )
            for d in trial["contrasts"].values():
                self.assertEqual(d["checks"], 0)
                self.assertGreater(d["html_bytes"], 0)
                self.assertEqual(d["miss"], -d["hit"])

    def test_effects_are_within_width_and_condition(self):
        for trial in self.results.values():
            for key, offset, delta in (
                ("linked_minus_plain", 0, 4112),
                ("both_minus_past", 0, 5994),
                ("past_minus_plain", 4, 458),
                ("both_minus_linked", 4, 2340),
            ):
                row = trial["contrasts"][key]
                self.assertEqual(row["hit"], offset)
                self.assertEqual(row["outside"], -offset)
                self.assertEqual(row["all"], offset // 2)
                self.assertEqual(row["registered_hit"], offset)
                self.assertEqual(row["registered_outside"], -offset)
                self.assertEqual(row["html_bytes"], delta)
            self.assertEqual(
                trial["same_reference_by_pair"],
                {"plain_and_linked": [True, True], "past_and_both": [True, True]},
            )

    def test_page_processors_and_receipts_are_not_interchangeable(self):
        for kind in (
            "replacement",
            "order",
            "shipping",
            "text",
            "consent",
            "time",
            "callback",
        ):
            trial = original()
            quotes = trial["reads"]["plain"]
            if kind == "replacement":
                quotes[0][3] = trial["reads"]["linked"][0][3]
            elif kind == "order":
                quotes[1], quotes[2] = quotes[2], quotes[1]
            elif kind == "shipping":
                quotes[1][5][1] = 0
            elif kind == "text":
                trial["cases"][0]["visual"]["plain"]["text"][1] = ""
            elif kind == "consent":
                trial["records"]["plain"][0][2]["since"] = trial["cases"][0]["stamp"]
            elif kind == "time":
                quotes[0][1] = trial["cases"][0]["due"] - 1
            else:
                trial["codes"][0] = [0, 1]
            renderer = audit.shelf.receipt
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                audit.validate(trial)
            self.assertIs(audit.shelf.receipt, renderer)

    def test_unconfirmed_frames_do_not_count_as_delivery(self):
        trial = original()
        copy = deepcopy(trial)
        proof = copy["cases"][0]["visual"]["both"]
        proof["frames"] = [
            [proof["blank"], [t for _, run in proof["frames"] for t in run]]
        ]
        replayed = audit.validate(copy)
        branch = replayed["by_mode"]["both"]
        self.assertEqual(branch["registered_hit"], 10)
        self.assertLessEqual(branch["hit"], 5)
        self.assertGreaterEqual(branch["unconfirmed"], 5)
        self.assertEqual(branch["opportunities"], 10)
        self.assertEqual(
            replayed["by_mode"]["past"], self.results["380"]["by_mode"]["past"]
        )
