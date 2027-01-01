"""Independent checks of issue boundaries, escaped repeats and check retries."""

from copy import deepcopy
from itertools import product
from unittest import TestCase

from optional import catch_renew_onecheck_data as study


class Identity(TestCase):
    def observations(self, *rows):
        report = study.panel()
        study.offers(report, rows)
        return report

    def test_overlap_and_same_terms_on_two_ids(self):
        rows = self.observations(
            (1, 8, "a", 1, 5), (1, 8, "b", 1, 5), (2, 8, "b", 1, 5)
        )
        self.assertEqual(rows["counts"]["sameTermsOtherIssuer"], 1)
        self.assertEqual(rows["issuer"]["terms"], {"miss": 1, "extra": 0, "kept": 1})
        self.assertEqual(rows["terms"]["issuer"], {"miss": 0, "extra": 1, "kept": 2})
        self.assertEqual(rows["issuer"]["revision"], {"miss": 0, "extra": 0, "kept": 2})

    def test_start_reused_number_and_end_shift(self):
        rows = self.observations(
            (1, 7, "a", 1, 3), (2, 7, "a", 1, 4), (4, 7, "a", 4, 5)
        )
        self.assertEqual(rows["issuer"]["number"]["miss"], 1)
        self.assertEqual(rows["issuer"]["startPrice"]["miss"], 0)
        self.assertEqual(rows["issuer"]["terms"]["extra"], 1)
        self.assertEqual(rows["counts"]["endEdit"], 1)
        self.assertEqual(rows["counts"]["reusedNumber"], 1)

    def test_new_low_is_not_every_price_change(self):
        rows = self.observations(
            *[(d, v, "a", 1, 8) for d, v in enumerate((7, 8, 6, 7, 6, 5), 1)]
        )
        self.assertEqual(rows["counts"]["issuerLow"], 3)
        self.assertEqual(rows["issuerLow"]["issuer"]["miss"], 2)
        self.assertEqual(rows["issuerLow"]["issuerPrice"]["extra"], 1)
        self.assertEqual(rows["issuer"]["issuerPrice"]["extra"], 3)

    def test_gap_is_not_an_observed_interruption(self):
        rows = self.observations((1, 7, "a", 1, 6), (5, 7, "a", 1, 6))
        self.assertEqual(rows["issuer"]["continuousTerms"]["extra"], 1)
        self.assertEqual(rows["issuer"]["terms"]["extra"], 0)

    def test_end_excluded_and_ordered(self):
        for rows in (
            [(3, 7, "a", 1, 3)],
            [(1, 0, "a", 1, 3)],
            [(1, 7, "", 1, 3)],
            [(2, 7, "a", 1, 3), (1, 5, "b", 1, 3)],
        ):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.observations(*rows)

    def test_first_per_key_is_evaluated_by_covered_episodes(self):
        # Two retained keys for the same label plus a third label entirely missed.
        result = study.matrix(("x",))
        study.measure(result, ("a", "a", "b", "c"), ((1, 2, 2, 3),))
        self.assertEqual(result["x"], {"kept": 3, "miss": 1, "extra": 1})


class Transitions(TestCase):
    def trace(self, *amounts):
        result = study.stock_report()
        study.trace(result, list(enumerate(amounts)))
        return result

    def test_same_price_restart_behind_hidden_outage(self):
        row = self.trace(10, 11, 10, 10, 10, 0, 10, 10)
        self.assertEqual(row["audit"]["afterStopSamePrice"], 1)
        self.assertEqual(row["3"]["counts"]["hiddenStop"], 1)
        self.assertEqual(row["3"]["keys"]["observedRun"]["miss"], 1)
        self.assertEqual(row["3"]["keys"]["stopSignal"]["miss"], 0)
        self.assertEqual(row["3"]["keys"]["peakSignal"]["miss"], 1)
        self.assertEqual(row["1"]["keys"]["price"]["miss"], 1)
        self.assertEqual(row["1"]["keys"]["observedRun"]["miss"], 0)

    def test_price_only_restart_and_never_observed_interval(self):
        row = self.trace(10, 11, 10, 11, 10, 11, 10, 10)
        self.assertEqual(row["3"]["counts"]["hiddenHigh"], 1)
        self.assertEqual(row["3"]["counts"]["unseen"], 1)
        self.assertEqual(row["3"]["keys"]["stopSignal"]["miss"], 1)
        self.assertEqual(row["3"]["keys"]["peakSignal"]["miss"], 0)
        self.assertEqual(row["3"]["keys"]["bothSignals"]["kept"], 2)

    def test_complete_interval_signals_for_all_short_histories(self):
        for values in product((0, 1, 2, 3), repeat=6):
            row = self.trace(2, 3, *values)
            mask = [0 < v <= 2 for v in (3, *values)]
            labels = []
            episode = 0
            for i, on in enumerate(mask):
                if on and not mask[i - 1]:
                    episode += 1
                labels.append(episode if on else 0)
            self.assertEqual(row["audit"]["intervals"], episode)
            for step in study.STEPS:
                case = row[str(step)]
                seen = len(set(labels[::step]) - {0})
                self.assertEqual(case["counts"]["seen"], seen)
                self.assertEqual(
                    case["keys"]["bothSignals"], {"kept": seen, "miss": 0, "extra": 0}
                )
                self.assertEqual(case["counts"]["unseen"], episode - seen)

    def test_empty_and_bad_clock(self):
        for values in ([], [0, 0, 5], [5, 5, 5], [5, 6]):
            row = self.trace(*values)
            self.assertEqual(row["audit"]["intervals"], 0)
        with self.assertRaises(ValueError):
            study.trace(study.stock_report(), [(4, 2), (4, 3)])


class CartsAndWorkers(TestCase):
    def test_readds_with_intervening_resets_and_unknown_price(self):
        events = [
            ("day1", 3, "00:00:00", 1, 1, 9),
            ("day1", 3, "00:00:00", 1, 2, 0),
            ("day1", 3, "00:00:00", 1, 1, 9),
            ("day1", 3, "00:00:01", 2, 1, 9),
            ("day1", 3, "00:00:02", 1, 3, 0),
            ("day1", 3, "00:00:05", 1, 1, 8),
            ("day1", 3, "00:05:05", 1, 1, 0),
            ("day2", 3, "00:05:06", 1, 1, 0),
        ]
        row = study.behavior(events)
        self.assertEqual(row["cart"], 6)
        self.assertEqual(row["first"], 3)
        self.assertEqual(row["repeat"], 3)
        self.assertEqual(row["within300"], 3)
        self.assertEqual(row["within5AfterReset"], 2)
        self.assertEqual(row["sameSecondAfterReset"], 1)
        self.assertEqual(row["afterResetSamePrice"], 1)
        self.assertEqual(row["unknownPrice"], 1)
        self.assertEqual(row["changedPrice"], 1)

    def test_lost_before_and_after_a_success(self):
        rows = study.failure(100, 4, 5, 7)
        self.assertEqual(rows["permanent"]["missed"], 12)
        self.assertEqual(rows["permanent"]["checks"], 95)
        self.assertEqual(rows["local"]["checks"], 407)
        self.assertEqual(rows["local"]["extraReceipts"], 300)
        self.assertEqual(rows["retry"]["checks"], 107)
        self.assertEqual(rows["retry"]["extraChecks"], 7)
        self.assertEqual(rows["sharedReceipt"]["checks"], 100)
        self.assertEqual(rows["sharedReceipt"]["attempts"], 112)
        with self.assertRaises(ValueError):
            study.failure(3, 2, 2, 2)

    def test_no_free_gain_for_one_worker(self):
        rows = study.failure(3, 1, 0, 0)
        self.assertTrue(all(row == rows["local"] for row in rows.values()))


class Offline(TestCase):
    def test_report_and_consistency(self):
        original = study.read()
        self.assertEqual(original["retail"]["total"]["audit"]["files"], 59)
        for path in (
            ("retail", "good_nov", "all", "issuer", "terms", "extra"),
            ("stock", "2025", "3", "counts", "seen"),
            ("behavior", "electronics", "counts", "afterResetSamePrice"),
            ("workers", "1", "ok", "local", "checks"),
        ):
            doc = deepcopy(original)
            section = doc
            for key in path[:-1]:
                section = section[key]
            section[path[-1]] = 1000000000
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.verify(doc)

    def test_published_tables_follow_aggregates(self):
        from itertools import groupby

        report = study.read()
        path = study.PLAN.with_name("catch-renew-onecheck-data.ko.md")
        rows = path.read_text(encoding="utf8").splitlines()
        tables = [
            list(group)[2:]
            for match, group in groupby(rows, key=lambda row: row.startswith("|"))
            if match
        ]
        main, stock, cart, workers = tables

        def values(line):
            return [
                int(n.strip().replace(",", ""))
                for cell in line.split("|")[2:-1]
                for n in cell.split("/")
            ]

        retail = report["retail"]["total"]["all"]
        for row, mode in zip(
            main,
            (
                "sku",
                "revision",
                "week",
                "price",
                "start",
                "period",
                "startPrice",
                "terms",
                "number",
                "issuer",
                "issuerPrice",
            ),
            strict=True,
        ):
            self.assertEqual(
                values(row),
                [retail["issuer"][mode]["kept"]]
                + [
                    retail[goal][mode][field]
                    for goal in ("issuer", "terms")
                    for field in ("miss", "extra")
                ],
            )
        for row, step in zip(stock, study.STEPS, strict=True):
            panel = report["stock"]["total"][str(step)]
            scores = panel["keys"]
            self.assertEqual(
                values(row),
                [
                    panel["counts"]["seen"],
                    panel["counts"]["unseen"],
                    scores["observedRun"]["miss"],
                    scores["observedRunPrice"]["miss"],
                    scores["observedRunPrice"]["extra"],
                    scores["stopSignal"]["miss"],
                    scores["peakSignal"]["miss"],
                    scores["bothSignals"]["miss"],
                    scores["bothSignals"]["extra"],
                ],
            )
        for row, store in zip(cart, ("cosmetics", "electronics"), strict=True):
            counts = report["behavior"][store]["counts"]
            self.assertEqual(
                values(row),
                [
                    counts[field]
                    for field in (
                        "cart",
                        "repeat",
                        "sameSecond",
                        "within5",
                        "within300",
                        "afterReset",
                        "afterResetSamePrice",
                    )
                ],
            )
        for row, mode in zip(
            workers, ("local", "permanent", "retry", "sharedReceipt"), strict=True
        ):
            costs = report["workers"]["4"]["after10"][mode]
            self.assertEqual(
                values(row),
                [
                    costs[field]
                    for field in ("attempts", "checks", "missed", "extraReceipts")
                ],
            )
