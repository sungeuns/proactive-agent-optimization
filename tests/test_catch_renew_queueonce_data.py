"""Direct oracles for approval handoff, unknown paths and grouped rechecks."""

from collections import Counter
from copy import deepcopy
from decimal import Decimal
from itertools import product
from unittest import TestCase

from optional import catch_renew_queueonce_data as study


class Eligibility(TestCase):
    def setUp(self):
        self.initial = study.Quote(100, True, True, True, 12, "one")

    def test_qualifying_price_and_limits_are_explicit(self):
        item = {
            "size": "one",
            "availability": True,
            "availabilityType": "InStoreAndOnline",
            "restrictions": {
                "promotionalLimit": 12,
                "retailLimit": 15,
                "liquorAgeRestrictionFlag": False,
                "tobaccoAgeRestrictionFlag": False,
                "restrictedByOrganisation": False,
            },
            "pricing": {
                "unit": {"quantity": 1, "isWeighted": False},
                "onlineSpecial": False,
                "promotionType": "SPECIAL",
                "now": Decimal("1.00"),
                "was": 2,
            },
        }
        self.assertEqual(study.quote(item), self.initial)
        for field, failed in (
            ("multiBuyPromotion", {}),
            ("onlineSpecial", True),
            ("memberPrice", 100),
        ):
            row = deepcopy(item)
            row["pricing"][field] = failed
            self.assertFalse(study.quote(row).qualified)
        for value in (True, 0, None):
            row = deepcopy(item)
            row["pricing"]["unit"]["quantity"] = value
            self.assertFalse(study.quote(row).qualified)
        item["pricing"]["now"] = Decimal("0.995")
        self.assertFalse(study.quote(item).special)
        item["restrictions"].pop("promotionalLimit")
        self.assertEqual(study.quote(item).limit, 0)

    def test_changes_hidden_by_matching_prices(self):
        cases = (
            ({"available": False}, study.STOP),
            ({"limit": 11}, study.LIMIT),
            ({"qualified": False}, study.TERMS),
            ({"size": "two"}, study.TERMS),
            ({"special": False}, study.PROMO),
            ({"price": 101}, study.OVER | study.DIFFERENT),
            ({"price": 99}, study.DIFFERENT),
        )
        for values, mask in cases:
            changed = self.initial._replace(**values)
            self.assertEqual(study.classify(self.initial, changed, 12), mask)
        self.assertEqual(
            study.classify(self.initial, self.initial._replace(limit=11), 1), 0
        )
        self.assertEqual(study.classify(self.initial, None, 1), study.GAP)

    def test_recovery_after_outage_is_a_distinct_episode(self):
        case = study.replay({(study.STOP, 0, study.STOP): 3, (0, 0, 0): 2})
        self.assertEqual(case["outcomes"]["restoredSame"], 3)
        self.assertEqual(case["methods"]["latestAll"]["wrong"], 3)
        self.assertEqual(case["methods"]["pathAll"]["wrong"], 0)
        self.assertEqual(case["methods"]["pathAll"]["checks"], 3)
        self.assertEqual(case["methods"]["triage"]["checks"], 0)
        study.verify_case(case)

    def test_lower_then_original_price_is_not_an_interruption(self):
        lower = study.DIFFERENT
        case = study.replay({(lower, 0, lower): 2, (lower, lower, 0): 3})
        self.assertEqual(case["outcomes"]["invalid"], 0)
        self.assertEqual(case["methods"]["reuse"]["correct"], 2)
        self.assertEqual(case["methods"]["quiet"]["lost"], 5)
        self.assertEqual(case["methods"]["triage"]["checks"], 3)
        self.assertEqual(case["methods"]["lagged"]["wrong"], 3)
        self.assertEqual(case["methods"]["pathAll"]["checks"], 5)
        study.verify_case(case)

    def test_unobserved_path_is_never_called_safe(self):
        case = study.replay({(study.GAP, 0, study.GAP): 5})
        self.assertEqual(case["outcomes"]["unknown"], 5)
        self.assertFalse(case["outcomes"]["known"])
        self.assertFalse(any(sum(row.values()) for row in case["methods"].values()))
        study.verify_case(case)

    def test_independent_constraints_prevent_observational_shortcuts(self):
        result = study.synthetic()
        self.assertEqual(result["outcomes"]["approved"], 48**2)
        self.assertEqual(result["outcomes"]["eligible"], 4)
        for field in study.FIELDS:
            self.assertGreater(result["methods"]["omit_" + field]["wrong"], 0)
        self.assertEqual(
            result["methods"]["always"]["correct"],
            result["methods"]["pathAll"]["correct"],
        )
        self.assertEqual(result["methods"]["triage"]["checks"], 2)

    def test_group_with_last_singleton_needs_no_second_bit(self):
        flags = [False] * 5
        flags[0] = flags[-1] = True
        group = study.blocks(flags)
        self.assertEqual(
            group["4"],
            {"bits": 2, "positive": 2, "checks": 5, "individual": 2, "refinedBits": 6},
        )
        self.assertEqual(group["1"]["checks"], 2)
        self.assertEqual(group["1"]["refinedBits"], 5)

    def test_every_short_bit_sequence(self):
        for flags in product((0, 1), repeat=9):
            result = study.blocks(flags)
            for size in study.BATCHES:
                selected = {i // size for i, b in enumerate(flags) if b}
                checks = sum(i // size in selected for i in range(len(flags)))
                row = result[str(size)]
                self.assertEqual(row["checks"], checks)
                self.assertEqual(row["individual"], sum(flags))
                self.assertEqual(row["positive"], len(selected))


class Clock(TestCase):
    def test_conflicting_values_vs_duplicate_rows_and_stock(self):
        audit = Counter()
        rows = study.timeline(
            [
                (4, 501),
                (0, 500),
                (0, 500),
                (1, 9999),
                (2, 150),
                (3, 800),
                (3, 700),
                (3, 600),
            ],
            audit,
        )
        self.assertEqual(rows, [(0, 500), (1, 0), (2, None), (3, None), (4, 501)])
        self.assertEqual(audit["conflicts"], 1)
        self.assertEqual(audit["conflictRows"], 3)
        self.assertEqual(audit["duplicates"], 1)
        self.assertEqual(audit["unavailable"], 1)

    def test_boundaries_and_lag(self):
        rows = [(0, 100), (5, 90), (30, 0), (60, 100)]
        outcomes = dict(study.fuel_paths(rows, 0))
        self.assertEqual(outcomes[1], (0, 0, 0))
        self.assertEqual(outcomes[5], (study.DIFFERENT, study.DIFFERENT, 0))
        self.assertEqual(
            outcomes[30], (study.DIFFERENT | study.STOP, study.STOP, study.DIFFERENT)
        )
        self.assertEqual(outcomes[60][1], 0)
        self.assertTrue(outcomes[60][0] & study.STOP)

    def test_render_races_against_direct_enumeration(self):
        # The last known price persists. Same-minute reports precede check and render.
        prices = (None, 0, 90, 100, 101)
        for values in product(prices, repeat=3):
            rows = list(zip((0, 1, 2, 6), (100, *values), strict=True))
            races = {
                str(d): {str(r): study.race_counter() for r in study.RENDER}
                for d in study.MINUTES
            }
            study.races_for_start(rows, 0, races)
            for delay in study.MINUTES:
                prefix = [value for t, value in rows if t <= delay]
                for render in study.RENDER:
                    final = [value for t, value in rows if t <= delay + render]
                    actual = races[str(delay)][str(render)]
                    self.assertEqual(actual["unknown"], int(None in final))
                    if None in final:
                        continue
                    eligible = all(0 < p <= 100 for p in prefix)
                    valid = all(0 < p <= 100 for p in final)
                    self.assertEqual(actual["atWake"], int(eligible))
                    self.assertEqual(
                        actual["stale"],
                        int(eligible and (not valid or prefix[-1] != final[-1])),
                    )
                    self.assertEqual(
                        actual["heldValid"], int(valid and prefix[-1] != final[-1])
                    )

    def test_missing_or_impossible_mask_rejected(self):
        for data in ({(0, 1, 0): 1}, {(128, 0, 0): 1}, {(0, 0, 0): -1}):
            with self.assertRaises(ValueError):
                study.replay(data)


class Aggregates(TestCase):
    def test_offline_accounting_and_source_pin(self):
        doc = study.read()
        self.assertEqual(
            sum(len(files) for files in doc["sources"]["retail"]["files"].values()), 54
        )
        self.assertEqual(len(doc["sources"]["fuel"]["files"]), 12)
        for path in (
            ("sources", "plan"),
            ("fuel", "total", "delays", "60", "methods", "always", "checks"),
            ("fuel", "Diesel", "render", "5", "1", "stale"),
            ("retail", "schedule", "delays", "q1d3", "blocks", "4", "individual"),
            ("retail", "supplement", "delays", "q12d1", "outcomes", "known"),
        ):
            altered = deepcopy(doc)
            section = altered
            for key in path[:-1]:
                section = section[key]
            section[path[-1]] = 9999999999
            with self.subTest(path=path), self.assertRaises(ValueError):
                study.verify(altered)

    def test_published_tables_match_verified_aggregates(self):
        from itertools import groupby

        report = study.read()
        path = study.PLAN.with_name("catch-renew-queueonce-data.ko.md")
        lines = path.read_text(encoding="utf-8").splitlines()
        tables = [
            list(group)[2:]
            for yes, group in groupby(lines, key=lambda line: line.startswith("|"))
            if yes
        ]
        fuel, methods, retail, groups = tables

        def numbers(row, skip=0):
            return [
                int(n.strip().replace(",", "")) for n in row.split("|")[1 + skip : -1]
            ]

        delays = report["fuel"]["total"]["delays"]
        for row, minutes in zip(fuel, study.MINUTES, strict=True):
            case = delays[str(minutes)]
            m = case["methods"]
            s = case["outcomes"]
            self.assertEqual(
                numbers(row),
                [
                    minutes,
                    s["known"],
                    s["unknown"],
                    m["reuse"]["wrong"],
                    s["invalid"],
                    s["lower"],
                    m["pathAll"]["checks"],
                    m["lagged"]["wrong"],
                ],
            )

        modes = (
            "reuse",
            "latestPrice",
            "latestPriceStock",
            "lagged",
            "quiet",
            "pathAll",
            "triage",
            "always",
        )
        for row, choice in zip(methods, modes, strict=True):
            scores = delays["60"]["methods"][choice]
            self.assertEqual(
                numbers(row, 1),
                [scores[key] for key in ("checks", "correct", "wrong", "lost")],
            )

        for row, (name, delay) in zip(
            retail, product(study.SALE, study.PAGES), strict=True
        ):
            case = report["retail"][name]["delays"][f"q1d{delay}"]
            s = case["outcomes"]
            m = case["methods"]
            self.assertEqual(
                numbers(row, 1),
                [s["known"], s["unknown"]]
                + [
                    m[key]["wrong"]
                    for key in (
                        "reuse",
                        "latestPrice",
                        "latestPriceStock",
                        "latestAll",
                        "pathPriceStock",
                    )
                ]
                + [m["pathAll"]["checks"]],
            )

        daily = report["retail"]["schedule"]["delays"]["q1d1"]
        for row, width in zip(groups, study.BATCHES, strict=True):
            budget = daily["blocks"][str(width)]
            self.assertEqual(
                numbers(row),
                [
                    width,
                    budget["bits"],
                    budget["checks"],
                    budget["refinedBits"],
                    budget["individual"],
                ],
            )

    def test_relative_cost_includes_signal_and_approval(self):
        case = study.read()["fuel"]["total"]["delays"]["60"]
        cost = case["cost"]
        self.assertAlmostEqual(cost["always"] / cost["1"]["checking"], 40.5, places=1)
        self.assertAlmostEqual(cost["always"] / cost["10"]["checking"], 8.72, places=2)
        self.assertAlmostEqual(
            cost["withInitialAlways"] / cost["1"]["withInitial"], 1.95, places=2
        )
        late = study.read()["retail"]["supplement"]["delays"]["q1d7"]["cost"]
        self.assertGreater(late["10"]["checking"], late["always"])
