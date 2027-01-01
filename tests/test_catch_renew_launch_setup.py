"""Offline regressions for the public state after each Launchpad form decision."""

import json
from unittest import TestCase

from optional import catch_renew_launch_setup as setup


class LaunchpadSetup(TestCase):
    def setUp(self):
        self.trials = json.loads(setup.RAW.read_bytes())
        self.data = self.trials[0]

    def event(self, name):
        return next(event for event in self.data["events"] if event[0] == name)

    def reject(self):
        with self.assertRaises(ValueError):
            setup.derive(self.data)

    def test_replay(self):
        report = setup.check()
        self.assertEqual(report["runs"], 2)
        row = report["perRun"]
        self.assertEqual(row["steps"], 42)
        self.assertEqual(row["guestReads"], 84)
        self.assertEqual(row["adminRenders"], 8)
        self.assertEqual(row["accepted"], 5)
        self.assertEqual(row["refused"], 32)
        self.assertEqual(
            row["refusalReasons"],
            {
                "consent": 1,
                "forbidden": 6,
                "invalid": 14,
                "stale": 4,
                "storage": 1,
                "unsupported": 6,
            },
        )

    def test_two_distinct_trials(self):
        with self.assertRaises(ValueError):
            setup.repeat([self.data, self.data])

    def test_every_denial_checks_saved_state_and_revision(self):
        for name, state, _, _ in self.data["events"]:
            if state[0] in {"inspect", "saved", "cleared"}:
                continue
            with self.subTest(name=name):
                state[2] = True
                self.reject()
                state[2] = False
                state[1].append(self.data["ids"][-1])
                self.reject()
                state[1].pop()

    def test_all_events_required(self):
        self.data["events"].pop()
        self.reject()

    def test_reject_wrong_form_decision(self):
        self.event("manage_woocommerce")[1][0] = "saved"
        self.reject()

    def test_no_support_for_any_unapproved_item(self):
        row = self.event("approve")[2][2]["items"][0].copy()
        row[:2] = [self.data["ids"][-1], "CL-09"]
        self.event("approve")[2][2]["items"].append(row)
        self.reject()

    def test_revoke_clears_both_views(self):
        for column in (2, 3):
            with self.subTest(column=column):
                after = self.event("staleAfterClear")[column][2]
                after["items"] = self.event("resave")[column][2]["items"]
                self.reject()
                after["items"] = []

    def test_public_field_types(self):
        self.event("approve")[3][2]["items"][0][5] = 1
        self.reject()

    def test_public_price_and_shipping(self):
        self.event("approve")[2][2]["items"][0][4] = 0
        self.reject()

    def test_hidden_item_not_in_bulletin(self):
        self.event("unpublish")[3][2]["items"] = self.event("add")[3][2]["items"]
        self.reject()

    def test_manual_override_cannot_change_saved_selection(self):
        self.event("lockedSave")[1][1] = [self.data["ids"][1]]
        self.reject()

    def test_no_identity_header(self):
        self.event("empty")[2][1] = 1
        self.reject()

    def test_exact_readonly_fields(self):
        for _, view in self.data["pages"]:
            view[0] = not view[0]
            self.reject()
            view[0] = not view[0]
            view[1].append("https://shop.invalid/#offerwatch=1.CL-01")
            self.reject()
            view[1].pop()

    def test_unspecified_data_or_changed_source(self):
        self.event("empty")[2][2]["extra"] = "unexpected"
        self.reject()
        del self.event("empty")[2][2]["extra"]
        self.data["inputs"]["tools/offerwatch_renew_launch_setup.php"] = "different"
        self.reject()
