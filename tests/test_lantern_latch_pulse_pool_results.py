"""Check both recorded screen trials and field counts without WP or source panels."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import pairwise
from unittest.mock import patch

from optional import lantern_latch_pulse_pool_audit as audit
from optional import lantern_latch_pulse_pool_field as field
from optional import lantern_latch_pulse_pool_screen as screen

ARMS = ("current_html", "history_html", "fixed", "shared")


def projection(totals, key):
    return tuple(totals[arm][key] for arm in ARMS)


def independent_counts(rows, arm):
    """Compute eligibility and actual single appearances from the saved evidence."""
    totals = Counter()
    for row in rows:
        frame = row["arms"][arm]
        totals["frames"] += len(frame["samples"])
        totals["notification_calls"] += len(frame["notify"])
        totals["holds"] += len(row["sync"][arm]["unknown"])
        for sku, (_, quote, _) in row["carts"].items():
            prices = [sum(step["edit"][1]["items"][sku][:2]) for step in row["steps"]]
            origin = None
            for n, (before, now) in enumerate(pairwise(prices), 2):
                if now > 100000:
                    origin = None
                elif before > 100000:
                    origin = n
            eligible = (
                origin is not None
                and quote["stock"]
                and quote["total"] == prices[-1]
                and row["case"] not in ("denied", "expired", "withdraw")
            )
            totals["eligible"] += eligible
            totals["controls"] += not eligible
            marker = f"{sku}={prices[-1]}"
            hits = [
                i
                for i, (_, label, _) in enumerate(frame["samples"])
                if marker in label.split(",")
            ]
            if not hits:
                continue
            left, right = hits[0], hits[-1]
            samples = frame["samples"]
            if (
                eligible
                and right - left + 1 == len(hits)
                and samples[right][0] - samples[left][2] >= 420
                and samples[right + 1][2] < row["deadline"]
            ):
                totals["single"] += 1
                totals["single_origin"] += [sku, prices[-1], origin] in frame["first"][
                    1
                ]["cards"]
    return totals


class Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs = [screen.read(again) for again in (False, True)]
        cls.grades = [screen.grade(doc, bool(i)) for i, doc in enumerate(cls.docs)]

    def test_independent_eligibility_and_observed_single_displays(self):
        for doc, grade in zip(self.docs, self.grades, strict=True):
            self.assertEqual(doc["before"], doc["after"])
            self.assertEqual(doc["after"]["orders"], 0)
            self.assertEqual(
                grade["states"], sum(len(row["steps"]) for row in doc["rows"])
            )
            self.assertEqual(
                grade["carts"], sum(len(row["carts"]) for row in doc["rows"])
            )
            self.assertEqual(
                grade["calls"], sum(projection(grade["arms"], "notification_calls"))
            )
            for arm in ARMS:
                expected = independent_counts(doc["rows"], arm)
                actual = grade["arms"][arm]
                self.assertEqual({k: actual[k] for k in expected}, dict(expected))
                self.assertEqual(actual["controls"], actual["silent"])
                self.assertEqual(
                    actual["eligible"], actual["single"] + actual["missed"]
                )
                for error in (
                    "unknown_frames",
                    "duplicates",
                    "late",
                    "wrong",
                    "short",
                    "unwanted",
                    "unrequested",
                ):
                    self.assertEqual(actual[error], 0)

    def test_first_four_slots_and_second_eight_slots(self):
        first, second = self.grades
        for stats, header, one, holds, eligible, calls in (
            (
                first,
                (41, 24, 17, 32, [546, 566]),
                (4, 9, 4, 7),
                (0, 0, 5, 2),
                9,
                (3, 6, 3, 5),
            ),
            (
                second,
                (61, 28, 24, 33, [533, 561]),
                (4, 12, 9, 10),
                (0, 0, 3, 2),
                12,
                (3, 8, 6, 7),
            ),
        ):
            self.assertEqual(
                tuple(
                    stats[k]
                    for k in ("states", "carts", "calls", "max_gap", "duration")
                ),
                header,
            )
            arms = stats["arms"]
            self.assertEqual(projection(arms, "eligible"), (eligible,) * 4)
            self.assertEqual(projection(arms, "single"), one)
            self.assertEqual(projection(arms, "single_origin"), one)
            self.assertEqual(projection(arms, "holds"), holds)
            self.assertEqual(projection(arms, "notification_calls"), calls)
        self.assertEqual(projection(first["arms"], "gzip"), (4128, 8404, 7744, 7747))
        self.assertEqual(projection(second["arms"], "gzip"), (4820, 10563, 9114, 9119))

    def test_common_and_expanded_cases_are_distinct(self):
        first, second = self.grades
        self.assertEqual(projection(screen.split(first), "single"), (4, 9, 4, 7))
        self.assertEqual(projection(screen.split(second), "single"), (4, 9, 9, 9))
        self.assertEqual(projection(screen.split(second, True), "single"), (0, 3, 0, 1))
        for name in ("borrow_first", "borrow_second"):
            self.assertEqual(projection(first["cases"][name], "single"), (0, 1, 0, 1))
        self.assertEqual(
            projection(first["cases"]["mixed_return"], "single"), (1, 2, 1, 2)
        )
        for grade, name in ((first, "simultaneous"), (second, "long_both")):
            self.assertEqual(projection(grade["cases"][name], "holds"), (0, 0, 2, 2))
            self.assertEqual(projection(grade["cases"][name], "single"), (0, 2, 0, 0))
        for grade in self.grades:
            for name in (
                "unchanged",
                "price",
                "stock",
                "withdraw",
                "denied",
                "expired",
            ):
                self.assertEqual(projection(grade["cases"][name], "silent"), (2,) * 4)
            self.assertEqual(projection(grade["cases"]["mixed"], "single"), (1,) * 4)

    def test_mutated_transfer_cart_authorization_or_retry_fails(self):
        for again, path, value in (
            (False, ("sync", "fixed", "unknown"), []),
            (False, ("init", "current_html", "sha256"), "a" * 64),
            (False, ("sync", "shared", "answer", "pending", "SKU0000", "origin"), 4),
            (True, ("carts", "SKU0000", 1, "fee"), 0),
            (True, ("arms", "shared", "first", 1, "status"), "denied"),
            (True, ("arms", "shared", "retry", 1, "cards"), [["SKU0000", 98000, 3]]),
            (True, ("arms", "shared", "samples", 0, 1), "unknown"),
        ):
            doc = deepcopy(self.docs[again])
            target = doc["rows"][0]
            for part in path[:-1]:
                target = target[part]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                screen.grade(doc, again)
        self.assertEqual(screen.run.SLOTS, 4)

    def test_wrong_price_pixels_are_counted_as_failure(self):
        doc = deepcopy(self.docs[False])
        samples = doc["rows"][0]["arms"]["shared"]["samples"]
        for row in samples:
            if row[1] == "SKU0000=98000":
                row[1] = "SKU0000=99000"
        changed = screen.grade(doc)["arms"]["shared"]
        self.assertEqual((changed["wrong"], changed["single"]), (1, 6))


class Field(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(field, "groups", side_effect=AssertionError):
            cls.record = field.read()
            cls.audit = audit.report()

    def test_primary_panels_and_endpoint_fallback(self):
        self.assertFalse(self.audit["replayed"])
        self.assertEqual(
            field.summary(self.record), {"missed": [501, 3], "reached": True}
        )
        totals = self.audit["total"]
        for policy, values in (
            ("fixed", (8636, 501, 71, 645, 9066, 2958)),
            ("shared", (9134, 3, 1, 12, 9136, 4048)),
        ):
            row = totals[policy]
            self.assertEqual(
                tuple(
                    row[k]
                    for k in ("groups", "cases", "eligible", "reentry", "current_only")
                ),
                (4059, 40590, 9137, 1395, 7742),
            )
            self.assertEqual(
                tuple(
                    row[k]
                    for k in (
                        "exact",
                        "missed",
                        "missed_reentry",
                        "unknown",
                        "with_fallback",
                        "all_fit",
                    )
                ),
                values,
            )
            self.assertEqual(row["current_only"] + row["reentry"], row["eligible"])
            self.assertEqual(
                row["with_fallback"], row["eligible"] - row["missed_reentry"]
            )
        self.assertEqual(totals["shared"]["better_blocks"], 429)
        self.assertEqual(totals["shared"]["wins"], 498)

    def test_each_group_and_limits_including_fuel_non_improvement(self):
        panels = self.record["panels"]
        for panel, groups, eligible, misses in (
            ("feb", 2317, 5247, (337, 1)),
            ("sep", 1742, 3890, (164, 2)),
            ("summer", 858, 1863, (127, 6)),
            ("autumn", 320, 791, (59, 2)),
            ("fuel", 195, 141, (82, 82)),
        ):
            self.assertEqual(panels[panel]["support"]["groups"], groups)
            rows = panels[panel]["results"]
            self.assertEqual(rows["4"]["fixed"]["95"]["eligible"], eligible)
            self.assertEqual(
                tuple(rows["4"][k]["95"]["missed"] for k in ("fixed", "shared")), misses
            )
            for slots in ("2", "4", "8", "32"):
                block = rows[slots]
                for pct in ("90", "95", "99"):
                    ref = block["fixed"][pct]
                    shared = block["shared"][pct]
                    self.assertEqual(shared["missed"], ref["missed"] - shared["wins"])
                    self.assertEqual(
                        shared["unknown"], ref["unknown"] - shared["fewer_holds"]
                    )
                    self.assertEqual(
                        shared["wrong_start"]
                        + shared["false_absence"]
                        + shared["losses"],
                        0,
                    )
                self.assertLessEqual(
                    block["fixed"]["space"]["all_fit"],
                    block["shared"]["space"]["all_fit"],
                )
        fuel = panels["fuel"]["results"]
        self.assertEqual(fuel["4"]["oldest"]["95"]["losses"], 2)
        self.assertEqual(fuel["8"]["shared"]["95"]["missed"], 54)
        self.assertEqual(fuel["32"]["fixed"]["95"]["missed"], 0)

    def test_invalid_aggregate_or_altered_published_bytes_rejected(self):
        for metric in (
            "losses",
            "wrong_start",
            "false_absence",
            "unknown",
            "wins",
            "eligible",
        ):
            corrupted = deepcopy(self.record)
            corrupted["panels"]["feb"]["results"]["4"]["shared"]["95"][metric] += 1
            with self.subTest(metric=metric), self.assertRaises(ValueError):
                field.check(corrupted)
        for module, attr, read in (
            (field, "FILE", field.read),
            (screen, "FILE", screen.read),
            (screen, "EXTRA", lambda: screen.read(True)),
        ):
            original = getattr(module, attr).read_bytes()
            with patch.object(module, attr) as file:
                file.read_bytes.return_value = original + b" "
                with self.assertRaises(ValueError):
                    read()
