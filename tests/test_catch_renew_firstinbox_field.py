"""Recovery evidence and hold cases must work without Hermes installed."""

import json
import unittest
from unittest.mock import patch

from optional import catch_renew_firstinbox_field as study
from optional import catch_renew_firstinbox_field_link as link


class FirstInboxFieldTests(unittest.TestCase):
    def test_hermes_recovery(self):
        result = study.frozen()
        copies = result["title_or_message_copies"]
        self.assertEqual(set(copies["before"].values()), {0})
        self.assertEqual(set(copies["after"].values()), {1})
        self.assertEqual(copies["export"][study.host.MSG], 12)
        self.assertEqual(copies["export"][study.host.CLI], 1)
        self.assertEqual(result["cli"]["busy"]["default"]["marker"], 0)
        self.assertEqual(result["cli"]["busy"]["pinned"]["marker"], 1)
        self.assertEqual(result["connected"]["output"]["total"], 109000)
        self.assertEqual(result["connected"]["reopen"], {"decision": "no_job"})

    def test_title_is_not_an_authorization(self):
        row = {"id": study.host.CLI, "title": study.host.MARK, "source": "cli"}
        self.assertTrue(study.pinned(json.dumps([row])))
        for change in (
            {"id": study.host.MSG},
            {"source": "cron"},
            {"title": study.host.IDLE},
        ):
            self.assertFalse(study.pinned(json.dumps([row | change])))
        for invalid in (json.dumps([row, row]), '[{"id":"a","id":"b"}]', "{}"):
            with self.assertRaises(ValueError):
                study.pinned(invalid)

    def test_no_quote_when_unpinned_or_watch_off(self):
        data = study.read_raw()["trial"]
        # The one recorded call initializes the old, interrupted card.
        for case in (
            "unpin",
            "different_thread",
            "withdrawn",
            "expired",
            "sold_out",
            "missing_quote",
        ):
            with (
                self.subTest(case=case),
                patch.object(link, "cart", wraps=link.cart) as mock,
            ):
                self.assertNotIn("total", study.exercise(data, case))
                self.assertEqual(mock.call_count, 1)

    def test_stale_and_changed_quotes(self):
        data = study.read_raw()["trial"]
        for name in ("cart_empty", "wrong_offer", "stale_request", "expired_quote"):
            self.assertEqual(study.exercise(data, name), {"decision": "rejected"})
        self.assertEqual(study.exercise(data, "one_over"), {"decision": "over"})
        self.assertEqual(
            study.exercise(data, "unpin_during_review"), {"decision": "changed"}
        )
        self.assertEqual(study.exercise(data, "lower_fee")["total"], 105000)

    def test_private_card_substitution(self):
        data = study.read_raw()["trial"]
        original = link.app.review

        def switched(*args):
            card = original(*args)
            if card["total"] != 110000:
                card["card"] = "different-private-card"
            return card

        with patch.object(link.app, "review", switched):
            self.assertEqual(
                study.exercise(data, "lower_price"), {"decision": "changed"}
            )

    def test_a_changed_transcript_fails(self):
        raw = study.read_raw()
        table = {r["id"]: r for r in raw["trial"]["export"]}
        table[study.host.MSG]["messages"][1][2] = "different"
        with self.assertRaises(ValueError):
            study.summarize(raw)

    def test_accidental_price_in_listing(self):
        data = study.read_raw()["trial"]["busy"]
        data["pinned"] = data["pinned"].replace(study.host.MARK, "110000원")
        with self.assertRaises(ValueError):
            study.visible(data, True)

    def test_same_profile_is_not_a_repeat(self):
        raw = study.read_raw()
        with self.assertRaises(ValueError):
            study.compare(raw, raw)

    def test_old_receipt_cannot_count_as_done(self):
        raw = study.read_raw()
        raw["trial"]["confirmed"]["stale_rejected"] = False
        with self.assertRaises(ValueError):
            study.summarize(raw)

    def test_ambient_profile_disabled(self):
        # The host path exists only inside the capture's mount namespace.
        with self.assertRaises(ValueError):
            link.linked("resume")
