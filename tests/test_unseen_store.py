"""Recheck the recorded public descriptions with the locked example set."""

import json
import unittest
from copy import deepcopy

from optional.unseen_store import (
    ARMS,
    FIELDS,
    LOCK,
    ORIGINAL,
    OUT,
    PHASES,
    locked,
    recover,
    render,
    score,
    sentence,
)
from tools import sale_card


class UnseenStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(OUT.read_bytes())
        cls.forms = locked()

    def test_corpus_and_identity(self):
        self.assertEqual(self.report["sha256"], LOCK)
        self.assertEqual(len(self.forms), 28)
        self.assertEqual(score(self.report), self.report["summary"])
        self.assertEqual(self.report["setup"]["id"], 10)
        self.assertEqual(
            self.report["setup"]["url"],
            "http://offerwatch.invalid/?product=example-lt-83",
        )
        self.assertEqual(self.report["orders"], 0)

    def test_merchant_readback_and_only_incremental_paragraph_bytes(self):
        for slug, template in self.forms.items():
            for arm in ARMS:
                for phase in PHASES:
                    with self.subTest(slug=slug, arm=arm, phase=phase):
                        row = self.report["rows"][slug][arm][phase]
                        author = render(template, arm, phase)
                        api = row["html"]
                        plain_bytes = len(render(template, "plain", phase).encode())
                        self.assertEqual(
                            len(author.encode()) - plain_bytes,
                            {"plain": 0, "cue": 1, "both": 341}[arm],
                        )
                        self.assertEqual(
                            len(api.encode()) - plain_bytes,
                            {"plain": 0, "cue": 1, "both": 171}[arm],
                        )
                        self.assertEqual(api == author, arm != "both")
                        self.assertEqual(sentence(api), sentence(author))
                        self.assertEqual(
                            api.count("data-ow-field="), 6 if arm == "both" else 0
                        )
                        self.assertNotIn("itemprop", api)
                        self.assertEqual(
                            api.count("#<span>105000</span>"), int(arm == "cue")
                        )
                        self.assertTrue(row["stored_same"])
                        self.assertIs(row["on_sale"], False)
                        self.assertEqual(row["price"], "150000")

    def test_recover_changes_without_the_second_markup(self):
        self.assertEqual(FIELDS["start"]["price"], FIELDS["start"]["identifier"])
        for row in self.report["rows"].values():
            for arm in ARMS:
                example = row[arm]["start"]["html"]
                update = row[arm]["cut"]["html"]
                got = recover(arm, example, update)
                if arm == "plain":
                    self.assertIsNone(got)
                    continue
                self.assertEqual(got, FIELDS["cut"])
                reread = sale_card.reread(ORIGINAL, example, sentence(update))
                self.assertEqual(reread["changed"], ["price", "validThrough"])
                self.assertTrue(reread["needs_live_check"])
                self.assertTrue(reread["same_campaign_label"])

    def test_incomplete_or_wrong_products_rejected(self):
        for mutation in ("merchant", "dropped", "wrong_sku", "other_corpus"):
            bad = deepcopy(self.report)
            if mutation == "merchant":
                bad["setup"]["identity"]["unfiltered"] = True
            elif mutation == "dropped":
                del bad["rows"]["extra-02"]["cue"]
            elif mutation == "wrong_sku":
                row = bad["rows"]["extra-18"]["plain"]["cut"]
                row["html"] = row["html"].replace("LT-83", "LT-84")
            else:
                bad["corpus"] = "different"
            with self.assertRaises(ValueError):
                score(bad)
