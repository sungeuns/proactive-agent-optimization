import unittest

from optional import lantern_sprint_panel as sprint


class SprintPanelTests(unittest.TestCase):
    def test_selection_attrition_new_and_cap(self):
        # A single big observation never qualifies. Later winners cannot join early.
        events = {(seller, t): 10 for seller in ("a", "b", "c", "d") for t in range(5)}
        events["e", 0] = 100
        events.update(
            {("a", 86400): 33, ("b", 86400): 2, ("e", 86400): 11, ("f", 86400): 10}
        )
        summary = sprint.summarize(events, 0, set("abcef"))
        last = summary["second"]
        self.assertEqual(summary["first"]["chosen"], 4)
        self.assertEqual(last["chosen_unseen"], 1)
        self.assertEqual(last["chosen_visible_no_drop"], 1)
        self.assertEqual(last["all_dense"]["sellers"], 3)
        self.assertEqual(last["new_to_drops"]["drops"], 10)
        results = sprint.review(summary)
        self.assertEqual(results["retained_fraction"], 0.25)
        self.assertEqual(results["covered_fraction"], 0.625)
        self.assertEqual(results["chosen_factor"], 17.5)
        self.assertEqual(results["chosen_capped_factor"], round(35 / 3, 4))
        self.assertEqual(results["targeted_fleet_factor"], round(56 / 23, 4))
        self.assertEqual(results["all_fleet_factor"], 14)

    def test_clean_pairs_boundary_and_duplicates(self):
        def row(sku, day, price, fee=2, flag="no"):
            fields = [1, sku, day, day * 86400, 1, price, fee, flag, "no"]
            return [str(x).encode() for x in fields]

        rows = [
            row(1, 1, 10),
            row(1, 2, 10, 1),
            row(1, 2, 10, 1),
            row(2, 1, 10),
            row(2, 2, 9),
            row(3, 1, 10),
            row(3, 2, 8),
            row(3, 2, 9),
            row(4, 0, 10),
            row(4, 2, 7),
            row(5, 1, 10),
            row(5, 2, 7, flag="yes"),
            row(6, 1, 10),
            row(6, 2, 9, 3),
            row(7, 1, 10),
            row(7, 2, 7, ""),
        ]
        data = sprint.scan(sprint.tag.products(rows), 0, 3)
        self.assertEqual(data["audit"]["extra_rows"], 2)
        self.assertEqual(data["audit"]["conflicts"], 1)
        self.assertEqual(data["audit"]["pairs"], 3)
        self.assertEqual(data["total"]["first"]["drops"], 0)
        self.assertEqual(data["total"]["second"]["all"]["drops"], 2)
        self.assertEqual(data["total"]["seller_seconds"], 1)
        self.assertEqual(data["shipping_only"]["drops"], 1)
        self.assertIsNone(sprint.review(data["total"])["retained_fraction"])

    def test_no_drops(self):
        result = sprint.review(sprint.summarize({}, 0, set()))
        self.assertTrue(all(v is None for v in result.values()))

    def test_pinned_panels(self):
        doc = sprint.verify()
        for run, rows, batches, chosen, retained in (
            ("1", 40370, 17177, 26, 8),
            ("2", 4445, 2688, 1, 1),
        ):
            panel = doc["panels"][run]["total"]
            self.assertEqual(panel["first"]["chosen"], chosen)
            self.assertEqual(panel["second"]["all"]["drops"], rows)
            self.assertEqual(panel["second"]["all"]["batches"], batches)
            self.assertEqual(panel["second"]["chosen_dense"]["sellers"], retained)
            self.assertGreater(doc["results"][run]["total"]["chosen_capped_factor"], 10)
            self.assertLess(doc["results"][run]["total"]["all_fleet_factor"], 3)
