"""Check online decisions, censoring and reproducibility on anonymous notices."""

import json
import unittest
from collections import Counter
from datetime import date, timedelta
from itertools import product

from optional import mend_market as lab
from tools.sale_times import Invalid

BASE = date(2026, 12, 1)
KEY = ("chain", "branch", "sale")


def page(day, end=5, *, terms=b"a", key=KEY):
    offer = lab.source.shift.a.c.Offer(BASE, BASE + timedelta(days=end), terms)
    return lab.source.page(BASE + timedelta(days=day), {key: offer} if key else {}, {})


class MendMarket(unittest.TestCase):
    def test_only_a_check_can_reveal_an_embedded_correction(self):
        early = [9, 9, 4, 4, 4]
        late = [9, 9, 9, 4, 4]
        self.assertEqual(lab.schedule("embedded", early), (2, 3))
        self.assertEqual(lab.schedule("embedded", late), (2, 4))
        self.assertEqual(lab.schedule("instant", late), (2, 3))
        self.assertEqual(lab.schedule("tomorrow", late), (2, 4))
        self.assertEqual(lab.schedule("tomorrow", early), (2, 3))
        self.assertEqual(lab.schedule("instant", [5, 2, 2, 5, 5]), (1, 2))
        self.assertEqual(lab.schedule("embedded", [4, 4, 6, 6, 6]), (2, 4))
        self.assertEqual(lab.schedule("instant", [4, 4, 4, 4, 6]), (2, 3))

    def test_all_online_policies_respect_prefix_and_budget(self):
        for name in ("embedded", "instant", "tomorrow"):
            decisions = {}
            for initial in (4, 5):
                for future in product((2, 3, 4, 5, "offer"), repeat=4):
                    path = (initial, *future)
                    booked = lab.schedule(name, path)
                    self.assertTrue(1 <= booked[0] < booked[1] <= 4)
                    for day in lab.DAYS:
                        visible = path[: day + 1]
                        prefix = tuple(k for k in booked if k <= day)
                        self.assertEqual(decisions.setdefault(visible, prefix), prefix)

    def test_missing_and_changed_terms_are_not_cancellations(self):
        pages = [
            page(0),
            page(1, key=None),
            page(2, key=(*KEY[:2], "other")),
            page(3, terms=b"b"),
            page(4),
        ]
        self.assertEqual(
            lab.extract(pages), [[[5, "branch", "offer", "changed", 5], 1]]
        )
        audit = lab.inventory(pages)["counts"]
        self.assertEqual(audit["branch_returned"], 1)
        self.assertEqual(lab.windows([*pages[:4], page(5)]), {})
        self.assertEqual(lab.changes([5, "branch", "changed", 5, 2]), {4: 2})

    def test_shared_reads_and_first_observed_deadline(self):
        rows = [
            [[5, 5, 4, 4, 8], 2],
            [[5, 5, 4, 8, 8], 3],
            [[5, 1, 1, 1, 1], 1],
        ]
        result = lab.score({"a": rows})
        count = result["population"]
        self.assertEqual(count["registered"], 6)
        self.assertEqual(count["target_3"], 2)
        self.assertEqual(count["target_4"], 3)
        self.assertEqual(count["target_unknown"], 1)
        self.assertEqual(count["already_ended"], 1)
        embedded = result["policies"]["embedded"]
        self.assertEqual(embedded["reads"], 12)
        self.assertEqual(embedded["shared"], 3)
        self.assertEqual(embedded["gain"], 2)
        self.assertEqual(embedded["loss"], 3)

    def test_only_dates_actually_in_the_archive_can_confirm_deadlines(self):
        pages = [page(0, 3), page(1, 6), page(2, 6), page(3, 6), page(5, 6)]
        complete = lab.attainable(pages)["counts"]["longer"]
        self.assertEqual(complete["signal"], 1)
        self.assertEqual(complete["embedded"], 1)
        truncated = lab.attainable(pages[:-1])["counts"]["longer"]
        self.assertEqual(truncated["embedded"], 0)
        self.assertEqual(truncated["embedded_extension"], 1)
        missed = lab.attainable([pages[0], pages[1], pages[-1]])["counts"]["longer"]
        self.assertEqual(missed["embedded"], 0)
        self.assertEqual(missed["signal"], 1)
        self.assertEqual(missed["old_page"], 0)
        shorter = lab.attainable([page(0, 5), page(1, 2)])["counts"]["shorter"]
        self.assertEqual(shorter["signal"], 1)
        self.assertEqual(shorter["delayed"], 0)
        late = lab.attainable([page(0, 5), page(2, 2)])["counts"]["shorter"]
        self.assertEqual(late["late"], 1)
        self.assertEqual(late["signal"], 0)

    def test_reproduction_of_reported_totals(self):
        data = lab.verify(json.loads(lab.OUT.read_bytes()))
        counts = Counter()
        policies = {name: Counter() for name in lab.METHODS}
        for shop in data["shops"].values():
            counts.update(shop["inventory"]["counts"])
            counts.update(shop["score"]["population"])
            for name, row in shop["score"]["policies"].items():
                policies[name].update(row)
        self.assertEqual((counts["linked"], counts["both_future"]), (234515, 0))
        self.assertEqual((counts["registered"], counts["emitted"]), (137331, 986))
        self.assertEqual(policies["initial"], policies["instant"])
        self.assertEqual(policies["embedded"], policies["tomorrow"])
        self.assertEqual(policies["first"]["any"] - policies["initial"]["any"], 4993)
        revisions = {"shorter": Counter(), "longer": Counter()}
        for archive in data["extended"].values():
            for direction, row in archive["counts"].items():
                revisions[direction].update(row)
        shorter = revisions["shorter"]
        longer = revisions["longer"]
        self.assertEqual(
            (shorter["edits"], shorter["signal"], shorter["delayed"]), (682, 389, 340)
        )
        self.assertEqual(
            (longer["edits"], longer["extension"], longer["embedded_extension"]),
            (4549, 3273, 3116),
        )

    def test_pinned_aggregate_and_counterfactuals(self):
        self.assertEqual(lab.source.digest(lab.OUT), lab.PIN)
        output = lab.verify(json.loads(lab.OUT.read_bytes()))
        for shop in output["shops"].values():
            summary = shop["score"]
            if not summary["population"]:
                continue
            base = summary["policies"]["initial"]
            for name, row in summary["policies"].items():
                self.assertEqual(row["hit"], base["hit"] + row["gain"] - row["loss"])
                self.assertEqual(
                    row["reads"],
                    summary["population"]["registered"] * (4 if name == "daily" else 2),
                )
        output["shops"]["bareket"]["score"]["population"]["registered"] += 1
        with self.assertRaises(Invalid):
            lab.verify(output)
