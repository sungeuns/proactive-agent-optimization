import csv
import io
import json
import subprocess
import sys
import unittest
from itertools import combinations, product
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.import_logs import InvalidLedger
from pilot.merchant_cases import ASSIGNMENTS, generate
from pilot.merchant_reuse import FIELDS, TEAMS, score

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/merchant/synthetic-reuse.csv"


def complete():
    """A known boundary case with no accuracy problems."""
    with SAMPLE.open() as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        if row["campaign"] == "2":
            row.update(rows[2], team=row["team"])
        row.update(issues_found=20, false_alarms=0, disjoint_found=2)
    return rows


def csv_stream(rows, fields):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    stream.seek(0)
    return stream


def evaluate(rows, permission="unknown", assignments=None):
    return score(csv_stream(rows, FIELDS), permission, assignments=assignments)


class MerchantReuseTests(unittest.TestCase):
    def test_empty_template_is_not_evidence(self):
        with (ROOT / "pilot/merchant-reuse.csv").open() as source:
            result = score(source)
        self.assertEqual(result["records"], 0)
        self.assertEqual(result["assignments"]["status"], "unverified")
        self.assertEqual(result["second_campaign"]["count_bounds"], [0, 5])
        self.assertEqual(result["second_campaign"]["outcomes"], {"missing": 5})
        self.assertEqual(result["second_campaign"]["three_team_threshold"], "withheld")
        self.assertEqual(result["first_campaign"]["tenfold_threshold"], "withheld")
        self.assertEqual(result["safety"]["status"], "unknown")
        self.assertFalse(result["adoption_verified"])

    def test_practice_file_does_not_pass_on_speed_alone(self):
        with SAMPLE.open() as source:
            result = score(source)
        self.assertEqual(result["records"], 15)
        first = result["first_campaign"]
        self.assertEqual(first["median_inspection_ratio"], 10)
        self.assertEqual(first["median_first_use_ratio"], 5)
        self.assertEqual(first["tenfold_threshold"], "not_met")
        self.assertEqual(result["teams"]["E"]["plugin_accuracy"], "failed")
        self.assertEqual(result["safety"]["disjoint_misses"], ["A/usual"])
        self.assertEqual(result["safety"]["status"], "review")
        second = result["second_campaign"]
        self.assertEqual(second["count_bounds"], [1, 2])
        self.assertEqual(second["three_team_threshold"], "not_met")
        self.assertEqual(
            second["outcomes"],
            {
                "qualified": 1,
                "assisted": 1,
                "stopped": 1,
                "cancelled": 1,
                "unobserved": 1,
            },
        )
        self.assertFalse(result["adoption_verified"])

    def test_boundary_and_order_independence(self):
        rows = complete()
        report = evaluate(rows)
        self.assertEqual(report, evaluate(rows[::-1]))
        self.assertEqual(
            report["first_campaign"]["first_methods"], {"usual": 3, "plugin": 2}
        )
        self.assertEqual(report["first_campaign"]["tenfold_threshold"], "met")
        self.assertEqual(report["second_campaign"]["three_team_threshold"], "met")
        self.assertEqual(report["scope"], "ledger_only")
        self.assertFalse(report["adoption_verified"])
        rows[6]["inspection_s"] = 999
        self.assertEqual(
            evaluate(rows)["first_campaign"]["tenfold_threshold"], "not_met"
        )

    def test_median_of_team_ratios_and_initial_costs(self):
        rows = complete()
        # Total usual time / total plugin time is below 10. Three individual ratios reach 10.
        rows[1]["inspection_s"] = 1800
        rows[1]["training_s"] = ""
        rows[0]["setup_s"], rows[1]["setup_s"] = 50, ""
        rows[7].update(repair_s=1000, recheck_s=1000)
        result = evaluate(rows)
        first = result["first_campaign"]
        self.assertEqual(first["median_inspection_ratio"], 10)
        self.assertEqual(first["tenfold_threshold"], "met")
        self.assertIsNone(first["median_first_use_ratio"])
        self.assertIsNone(result["teams"]["A"]["first_use_ratio"])
        self.assertEqual(result["teams"]["C"]["first_use_ratio"], 5)
        rows[1]["training_s"] = 0
        self.assertEqual(
            evaluate(rows)["teams"]["A"]["first_use_ratio"], round(800 / 1850, 4)
        )

    def test_no_selection_of_only_complete_pairs(self):
        for change in (
            {"checked_rows": 99},
            {"checked_rows": ""},
            {"inspection_s": ""},
            {"inspection_s": 0},
            {"inspection_s": 1801},
            {"status": "timed_out"},
            {"status": "stopped"},
            {"status": "unobserved"},
            {"status": "cancelled"},
            None,
        ):
            with self.subTest(change=change):
                rows = complete()
                if change:
                    rows[1].update(change)
                else:
                    rows.pop(1)
                first = evaluate(rows)["first_campaign"]
                self.assertEqual(first["complete_pairs"], 4)
                self.assertIsNone(first["median_inspection_ratio"])
                self.assertEqual(first["tenfold_threshold"], "withheld")

    def test_missing_accuracy_differs_from_observed_failure(self):
        for field, value, expected in (
            ("issues_found", "", "withheld"),
            ("false_alarms", "", "withheld"),
            ("issues_found", 19, "not_met"),
            ("false_alarms", 1, "not_met"),
        ):
            with self.subTest(field=field, value=value):
                rows = complete()
                rows[1][field] = value
                self.assertEqual(
                    evaluate(rows)["first_campaign"]["tenfold_threshold"], expected
                )

    def test_incident_review_is_independent_and_never_inferred_from_no_data(self):
        rows = complete()
        self.assertEqual(evaluate(rows)["safety"]["status"], "unknown")
        self.assertEqual(
            evaluate(rows, "no")["safety"]["status"], "no_reported_incident"
        )
        self.assertEqual(evaluate(rows, "yes")["safety"]["status"], "review")
        rows[2]["disjoint_found"] = ""
        self.assertEqual(
            evaluate(rows, "no")["safety"]["disjoint_unconfirmed"], ["A/second"]
        )
        rows[2]["issues_found"] = 1
        rows[1].update(disjoint_found=1, issues_found=19)
        risk = evaluate(rows, "no")["safety"]
        self.assertEqual(risk["status"], "review")
        self.assertEqual(risk["disjoint_misses"], ["A/plugin", "A/second"])

    def test_independent_second_campaign_requires_all_conditions(self):
        for changes, reason in (
            ({"checked_rows": 99}, "partial"),
            ({"without_help": 0}, "assisted"),
            ({"before_deadline": 0}, "late"),
            ({"status": "timed_out"}, "timed_out"),
            ({"method": "usual"}, "no_plugin"),
            ({"method": "other"}, "no_plugin"),
            ({"method": ""}, "missing_fields"),
            ({"without_help": ""}, "missing_fields"),
            ({"before_deadline": ""}, "missing_fields"),
            ({"checked_rows": ""}, "missing_fields"),
        ):
            with self.subTest(changes=changes):
                rows = complete()
                rows[2].update(changes)
                result = evaluate(rows)
                self.assertEqual(result["teams"]["A"]["second"], reason)
                self.assertEqual(result["second_campaign"]["qualified"], 4)

    def test_all_1024_patterns_of_qualified_failed_missing_unobserved(self):
        rows = complete()
        for pattern in product(
            ("qualified", "late", "missing", "unobserved"), repeat=5
        ):
            entries = []
            for team, state in zip(TEAMS, pattern):
                if state != "missing":
                    entries.append(
                        dict(
                            rows[2],
                            team=team,
                            before_deadline=int(state != "late"),
                            status="unobserved"
                            if state == "unobserved"
                            else "completed",
                        )
                    )
            result = evaluate(entries)["second_campaign"]
            low = pattern.count("qualified")
            high = 5 - pattern.count("late")
            self.assertEqual(result["count_bounds"], [low, high])
            self.assertEqual(result["denominator"], 5)
            self.assertEqual(
                result["three_team_threshold"],
                "met" if low >= 3 else "not_met" if high < 3 else "withheld",
            )

    def test_reject_impossible_combinations_and_invalid_values(self):
        for changes in (
            {"team": "AB"},
            {"team": "F"},
            {"campaign": 3},
            {"method": "other"},
            {"sequence": 2},
            {"status": "ok"},
            {"inspection_s": "1.0"},
            {"training_s": -1},
            {"setup_s": 0},
            {"checked_rows": 101},
            {"issues_found": 21},
            {"false_alarms": 81},
            {"disjoint_found": 3},
            {"issues_found": 1},
            {"disjoint_found": 1},
            {"without_help": 2},
            {"checked_rows": 20, "false_alarms": 1},
            {"checked_rows": 1, "issues_found": ""},
        ):
            with self.subTest(changes=changes), self.assertRaises(InvalidLedger):
                rows = complete()
                rows[0].update(changes)
                evaluate(rows)
        rows = complete()
        for extra in (rows[0], rows[2], dict(rows[2], method="other")):
            with self.assertRaises(InvalidLedger):
                evaluate([*rows, extra])
        for change in ({"method": "none"}, {"sequence": 1}, {"setup_s": 1}):
            with self.assertRaises(InvalidLedger):
                evaluate([dict(rows[2], **change)])
        rows[0]["sequence"], rows[1]["sequence"] = 2, 1
        with self.assertRaises(InvalidLedger):
            evaluate(rows)

    def test_bad_header_column_count_and_malformed_private_file(self):
        for text in (
            "",
            "team,notes\n",
            ",".join(FIELDS) + "\nA,2\n",
            SAMPLE.read_text().rstrip() + ",extra\n",
        ):
            with self.assertRaises(InvalidLedger):
                score(io.StringIO(text))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "private-name.csv"
            command = [sys.executable, "-B", "-m", "pilot.merchant_reuse", str(path)]
            for content in (
                '"private-name',
                SAMPLE.read_text().replace("A,1", "private-name,1"),
            ):
                path.write_text(content)
                result = subprocess.run(
                    command, cwd=ROOT, capture_output=True, text=True, check=False
                )
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("private-name", result.stderr)
            path.write_text(SAMPLE.read_text(), encoding="utf-8-sig")
            result = subprocess.run(
                [*command, "--unauthorized-values", "yes"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertEqual(
                json.loads(result.stdout)["safety"]["unauthorized_values"], "yes"
            )


class AssignmentTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name) / "kit"
        self.seed = "d1" * 32
        generate(root, self.seed)
        self.path = root / "private/assignments.csv"
        with self.path.open() as stream:
            self.plan = list(csv.DictReader(stream))
        self.rows = complete()
        order = {(r["team"], r["method"]): r["sequence"] for r in self.plan}
        for row in self.rows:
            if row["campaign"] == "1":
                row["sequence"] = order[row["team"], row["method"]]

    def test_partial_ledger_preserves_missingness_and_free_choice(self):
        self.rows[2]["method"] = "other"
        rows = self.rows[:-1]
        original = evaluate(rows)
        result = evaluate(
            rows[::-1], assignments=csv_stream(self.plan[::-1], ASSIGNMENTS)
        )
        self.assertEqual(
            result["assignments"],
            {
                "status": "partial",
                "matched_records": 14,
                "expected_records": 15,
            },
        )
        self.assertEqual(result["second_campaign"], original["second_campaign"])
        self.assertEqual(result["teams"]["E"]["second"], "missing")
        self.assertEqual(result["teams"]["A"]["second"], "no_plugin")
        self.rows[0]["sequence"] = ""
        with self.assertRaises(InvalidLedger):
            evaluate(self.rows, assignments=csv_stream(self.plan, ASSIGNMENTS))

    def test_cli_catches_balanced_switch_without_disclosing_private_values(self):
        ledger = self.path.with_name("observations.csv")
        command = [
            sys.executable,
            "-B",
            "-m",
            "pilot.merchant_reuse",
            str(ledger),
            "--assignments",
            str(self.path),
        ]

        def run():
            ledger.write_text(csv_stream(self.rows, FIELDS).getvalue())
            result = subprocess.run(
                command, cwd=ROOT, capture_output=True, text=True, check=False
            )
            for value in (self.seed, str(self.path), *(r["batch"] for r in self.plan)):
                self.assertNotIn(value, result.stdout + result.stderr)
            return result

        matched = run()
        self.assertEqual(matched.returncode, 0)
        report = json.loads(matched.stdout)
        self.assertEqual(report["assignments"]["status"], "matched")
        self.assertEqual(report["assignments"]["matched_records"], 15)
        self.assertFalse(report["adoption_verified"])
        # Reverse two opposing orders. Global 3:2 balance still appears correct.
        first = {r["method"]: r["team"] for r in self.plan if r["sequence"] == "1"}
        for row in self.rows:
            if row["campaign"] == "1" and row["team"] in first.values():
                row["sequence"] = "2" if row["sequence"] == "1" else "1"
        self.assertEqual(evaluate(self.rows)["assignments"]["status"], "unverified")
        switched = run()
        self.assertEqual(switched.returncode, 2)
        self.assertEqual(switched.stdout, "")
        self.assertIn("does not match assignment", switched.stderr)

    def test_all_100_balanced_order_comparisons(self):
        def with_order(rows, usual_first):
            for row in rows:
                if row["campaign"] == "1":
                    first = "usual" if row["team"] in usual_first else "plugin"
                    yield dict(row, sequence="1" if row["method"] == first else "2")
                else:
                    yield row

        for assigned, observed in product(combinations(TEAMS, 3), repeat=2):
            plan = csv_stream(with_order(self.plan, assigned), ASSIGNMENTS)
            ledger = with_order(self.rows, observed)
            if assigned == observed:
                result = evaluate(ledger, assignments=plan)
                self.assertEqual(result["assignments"]["status"], "matched")
            else:
                with self.assertRaisesRegex(InvalidLedger, "does not match assignment"):
                    evaluate(ledger, assignments=plan)

    def test_invalid_allocations_even_when_ledger_empty(self):
        plan = self.plan

        def edited(i, **change):
            rows = plan.copy()
            rows[i] = dict(plan[i], **change)
            return rows

        wrong_balance = [dict(r) for r in plan]
        wrong_balance[0]["sequence"], wrong_balance[1]["sequence"] = "2", "1"
        for rows in (
            plan[:-1],
            [*plan, dict(plan[0], batch="0" * 12)],
            edited(0, team="AA"),
            edited(0, campaign="3"),
            edited(0, method=plan[1]["method"]),
            edited(0, sequence="2"),
            edited(0, sequence=""),
            edited(0, batch=""),
            edited(0, batch=self.seed),
            edited(2, method="plugin"),
            edited(2, sequence="1"),
            edited(2, batch=plan[0]["batch"]),
            wrong_balance,
        ):
            with self.assertRaises(InvalidLedger) as failure:
                evaluate([], assignments=csv_stream(rows, ASSIGNMENTS))
            self.assertNotIn(self.seed, str(failure.exception))
            self.assertNotIn(plan[0]["batch"], str(failure.exception))
        for text in ("", "bad_header\n", ",".join(ASSIGNMENTS) + "\nA,1\n"):
            with self.assertRaises(InvalidLedger):
                evaluate([], assignments=io.StringIO(text))
