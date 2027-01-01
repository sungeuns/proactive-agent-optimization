import json
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from itertools import permutations, product
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from optional import catch_renew_stitch as lab
from optional import catch_renew_stitch_agreement as follow
from optional import catch_renew_stitch_cost as costs
from optional import catch_renew_stitch_kit as kit
from tools import offerwatch_renew_stitch as join
from tools import offerwatch_renew_stitch_agreement as guard

a = join.a
KEY = ["Demo", "RP-01", "63122"]
DAY = 20500
T = DAY * a.DAY
H, L = 105000, 100000
WEEK = [H, H, L, L, H, H, H]
RAW = a.encode(a.public(KEY, [*WEEK, L], 4, T, T + 4000), "json")


def record(values=WEEK, key=KEY, day=DAY):
    return a.history(key, values, day, compact=False)


def determine(merged):
    return a.compare(a.decode(RAW), a.archive(merged), KEY, L, 5000, consent=True)


class PriceConsensus(unittest.TestCase):
    def test_daily_rules(self):
        for col in product((None, L, H, H + 1), repeat=3):
            rows = [[x] * 7 for x in col]
            modes = {
                "single": col[0],
                "best": next((x for x in col if x), None),
                "both": col[0] if col[0] == col[1] else None,
                "union": next((x for x in col[:2] if x), None)
                if len(set(col[:2]) - {None}) <= 1
                else None,
                "vote": next((v for v in col if v and col.count(v) >= 2), None),
            }
            for method, v in modes.items():
                self.assertEqual(join.choose(rows, method), [v] * 7)
            use = modes["vote"] if len(set(col) - {None}) == 1 else None
            self.assertEqual(guard.consistent(rows), [use] * 7)

    def test_complementary(self):
        rows = [
            record([None if j % 3 == i else x for j, x in enumerate(WEEK)])
            for i in range(3)
        ]
        for order in permutations(rows):
            self.assertEqual(
                determine(join.combine(RAW, list(order), "vote")), "candidate"
            )
            self.assertEqual(determine(guard.combine(RAW, list(order))), "candidate")
        for mode in ("single", "best", "both"):
            self.assertEqual(determine(join.combine(RAW, rows, mode)), "hold")

    def test_conflict_keeps_other_days(self):
        for j, want in ((0, "hold"), (2, "candidate"), (6, "hold")):
            changed = WEEK.copy()
            changed[j] += 1
            sources = [record(), record(), record(changed)]
            self.assertEqual(determine(guard.combine(RAW, sources)), want)
            self.assertEqual(determine(join.combine(RAW, sources, "vote")), "candidate")

    def test_mismatch_and_pending(self):
        for alt in [
            record(key=["Other", *KEY[1:]]),
            record(key=KEY[:2] + ["01234"]),
            record(key=["Demo", "RP-02", KEY[2]]),
            record(day=DAY - 1),
            record(day=DAY + 1),
            b"pending",
        ]:
            rows = [record(), alt, alt]
            self.assertEqual(determine(guard.combine(RAW, rows)), "hold")
            self.assertEqual(determine(join.combine(RAW, rows, "vote")), "hold")
            self.assertEqual(determine(join.combine(RAW, rows, "union")), "candidate")

    def test_dont_count_one_day_twice(self):
        four = record([H, H, L, L, L, H, H])
        self.assertEqual(determine(join.combine(RAW, [four] * 3, "vote")), "conflict")

    def test_bad_documents(self):
        for x in (
            record() + b"\n",
            b"[]",
            b"",
            a.history(KEY, WEEK, DAY, compact=True),
        ):
            for fn in (guard.combine, lambda s, r: join.combine(s, r, "vote")):
                with self.assertRaises(ValueError):
                    fn(RAW, [x, record(), record()])
        for rows in ([record()], [record()] * 4):
            with self.assertRaises(ValueError):
                join.combine(RAW, rows, "vote")
        with self.assertRaises(ValueError):
            join.combine(RAW, [record()] * 3, "automatic")

    def test_illustrations(self):
        d = kit.bundle()
        with tempfile.TemporaryDirectory() as home:
            p = Path(home) / "study.zip"
            p.write_bytes(d)
            with ZipFile(p) as z:
                self.assertIsNone(z.testzip())
                seller = z.read("seller.csv")
                observers = [z.read(x + ".csv") for x in "ABC"]
                for m, wanted in (
                    ("single", "hold"),
                    ("vote", "candidate"),
                    ("union", "candidate"),
                ):
                    self.assertEqual(
                        join.exercise(seller, observers, L, 5000, L, True, m), wanted
                    )
                    self.assertEqual(
                        join.exercise(seller, observers, L, 5000, L, False, m),
                        "revoked",
                    )
                    self.assertEqual(
                        join.exercise(seller, observers, L, 5000, L + 1, True, m),
                        "cart",
                    )

    def test_path_and_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            sale, *sources = [Path(tmp).resolve() / p for p in "SABC"]
            join.agent.update(sale, RAW)
            for source in sources:
                join.agent.update(source, record())
            initial = join.agent.load

            def swapping(path, private=False):
                result = initial(path, private)
                if path == sources[-1]:
                    join.agent.update(sources[0], record())
                return result

            for fn in (guard.snapshot, lambda s, r: join.snapshot(s, r, "vote")):
                self.assertEqual(determine(fn(sale, sources)), "candidate")
                with self.assertRaises(ValueError):
                    fn(sale, [sources[0]] * 3)
                with (
                    patch.object(join.agent, "load", side_effect=swapping),
                    self.assertRaises(ValueError),
                ):
                    fn(sale, sources)
                sources[-1].chmod(0o644)
                with self.assertRaises(ValueError):
                    fn(sale, sources)
                sources[-1].chmod(0o600)

    def test_external_client(self):
        with tempfile.TemporaryDirectory() as tmp:
            with ZipFile(kit.KIT if kit.KIT.exists() else kit.ROOT / kit.KIT.name) as z:
                z.extractall(tmp)

            def call(*args):
                return subprocess.check_output(
                    [sys.executable, "-I", "-B", "-S", *args], cwd=tmp, timeout=50
                )

            response = json.loads(call("try.py"))
            self.assertEqual(
                response["steps"],
                [
                    "watching",
                    "pending",
                    "hold",
                    "check",
                    "claimed",
                    "consumed",
                    "revoked",
                ],
            )
            self.assertEqual(
                [response[p] for p in ("sent", "orders", "afterRestart")], [0, 0, 1]
            )
            self.assertTrue(call("calendar.py", "--self-test"))
            fixed = (
                "slots.py",
                "offer.json",
                "clock-A.csv",
                "clock-B.csv",
                "clock-C.csv",
                "--utc",
                "09:00:00",
                "--origins",
                "Alpha",
                "Beta",
            )
            report = json.loads(call(*fixed, "Gamma", "--review"))
            self.assertEqual(report["days"], ["agreed"] * 7)
            self.assertEqual(report["differentTime"], 1)
            self.assertEqual(
                json.loads(call(*fixed, "beta", "--review"))["days"][-1], "single"
            )
            self.assertIsNone(a.reference(a.archive(call(*fixed, "Beta")))[0])
            self.assertEqual(a.reference(a.archive(call(*fixed, "Gamma"))), [H, H, H])
            self.assertTrue(
                call("calendar.py", "calendar.csv", "observations.csv", "--review")
            )


class Economics(unittest.TestCase):
    def test_probability_against_subsets(self):
        for n, y, s in product(range(7), (0, 1), (0, 0.3, 0.75, 1)):
            probability = 0
            for days in product((False, True), repeat=n + 1):
                if days[-1] and sum(days[:-1]) + y >= 5:
                    probability += s ** sum(days) * (1 - s) ** days.count(False)
            self.assertAlmostEqual(costs.chance(n, y, s), probability)

    def test_cost_and_success_by_exhaustion(self):
        for p, shared in product((0, 10, 50, 100, 500, 1000), (True, False)):
            loss = p / 1000
            outcomes = costs.policies(p, shared)
            hits = dict.fromkeys(outcomes, 0)
            spent = hits.copy()
            for flags in product((0, 1), repeat=3):
                if shared and len(set(flags)) > 1:
                    continue
                path = flags[:1] if shared else flags
                weight = loss ** path.count(0) * (1 - loss) ** sum(path)
                a, b, c = flags
                for name, ok, cost in (
                    ("single", a, 1),
                    ("both", a and b, 2),
                    ("retry", a or b or c, 1 if a else 2 if b else 3),
                    ("vote", sum(flags) >= 2, 3),
                    ("decide", sum(flags) >= 2, 2 if a == b else 3),
                ):
                    hits[name] += weight * ok
                    spent[name] += weight * cost
            for method, (success, cost) in outcomes.items():
                self.assertAlmostEqual(hits[method], success)
                self.assertAlmostEqual(spent[method], cost)

    def test_pins(self):
        for module in (costs, follow):
            raw = module.OUT.read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), module.PIN)
            self.assertEqual(json.loads(raw), module.payload())

    def test_disagreement_boundary(self):
        d = follow.count_variants()
        self.assertEqual(d["twoAgainstOne"]["guard"][2], 0)
        self.assertEqual(d["twoAgainstOne"]["vote"][2], 246)
        self.assertEqual(d["twoAgainstGap"]["guard"][2], 246)
        self.assertEqual(sum(d["twoAgainstGap"]["guard"]), 2688)

    def test_unsafe_consensus(self):
        choices = {case["scene"]: case["decisions"] for case in follow.cases()}
        self.assertEqual(choices["wrong_ab"]["guard"], "hold")
        self.assertEqual(choices["wrong_ab"]["vote"], "candidate")
        self.assertEqual(choices["no_dissent"]["guard"], "candidate")
        for method in follow.OPTIONS:
            self.assertEqual(choices["retract"][method], "pending")
            self.assertEqual(choices["withdraw"][method], "revoked")
            self.assertEqual(choices["late"][method], "cart")


class Screens(unittest.TestCase):
    def test_receipts(self):
        evidence = lab.payload()
        self.assertEqual(evidence, json.loads(lab.OUT.read_bytes()))
        self.assertEqual(evidence["total"]["cases"], 500)
        baseline = evidence["comparison"]["baseline"]
        self.assertTrue(
            all(r["eligible"] == 44 and r["cases"] == 72 for r in baseline.values())
        )
        self.assertEqual(baseline["single"]["decisions"]["candidate"], 32)
        self.assertEqual(baseline["vote"]["decisions"]["candidate"], 52)
        self.assertEqual(
            len([x for x in evidence["runs"] if x["scene"] == "retract" and x["sent"]]),
            0,
        )

    def test_changed_bytes(self):
        store = lab.read("first")
        store["runs"][0]["lanes"][0]["combined"][0] += 1
        with self.assertRaises(ValueError):
            lab.audit(store, False)

    def test_removed_correction(self):
        store = lab.read("repeat")
        lane = store["runs"][0]["lanes"][0]
        self.assertTrue(lane["correction"])
        lane["correction"] = None
        with self.assertRaises(ValueError):
            lab.audit(store, True)

    def test_early_receipt(self):
        store = lab.read("first")
        store["runs"][0]["lanes"][0]["mergeAt"] = store["runs"][0]["start"]
        with self.assertRaises(ValueError):
            lab.audit(store, False)
