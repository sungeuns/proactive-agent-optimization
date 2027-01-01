"""Check budgets with independent day-by-day decisions, not just stored totals."""

import io
import itertools
import json
import random
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_bank as b
from optional import catch_renew_bank_kit as kit
from optional import catch_renew_bank_list as lists


class TestBudget(unittest.TestCase):
    def test_evidence(self):
        p = b.verified()
        a = p["data"]["2024Q3"]
        self.assertEqual(
            (a["counts"]["episodes"], a["counts"]["fixed"]), (49223, 28882)
        )
        self.assertEqual(sum(sum(d["daily"]) for d in p["data"].values()), 57012237)
        self.assertEqual(
            sum(d["counts"]["episodes"] for d in p["data"].values()), 453338
        )
        self.assertEqual(
            sum(d["results"]["now"]["two"]["hit"] for d in p["data"].values()), 440557
        )
        a["results"]["now"]["two"]["checks"] += 1
        with self.assertRaises(ValueError):
            b.audit(p)

    def test_day_reference(self):
        rng = random.Random(417)
        for n in range(1, 93):
            for _ in range(3):
                flags = [rng.random() < 0.26 for i in range(n)]
                lag = rng.choice([0, 1])
                scheduled = [(i + lag, i) for i, yes in enumerate(flags) if yes]
                for limit, tail, rule, _ in b.MODES.values():
                    left = n // 7 if rule == "prepaid" else 0
                    ref = []
                    used = 0
                    for i in range(n):
                        if i % 7 == 0:
                            if i + 7 > n and not tail:
                                break
                            used = 0
                            if i + 7 <= n and rule != "prepaid":
                                left = min(limit, left + 1)
                        if left and i >= lag and flags[i - lag]:
                            ref.append((i, i - lag))
                            left -= 1
                            used += 1
                        elif (
                            i % 7 == 6
                            and not used
                            and (rule == "weekly" or rule == "repair" and left == 2)
                        ):
                            ref.append((i, None))
                            left -= 1
                    self.assertEqual(b.visits(n, scheduled, limit, tail, rule), ref)
                    self.assertLessEqual(len(ref), n // 7)
                    if rule != "prepaid":
                        for i, (d, _) in enumerate(ref):
                            self.assertLessEqual(i, d // 7)

    def test_all_short_sequences(self):
        for a in itertools.product((-1, 90, 110), repeat=7):
            truth, drops, episodes = b.trace(a, 90, 100)
            highs = []
            crossings = []
            for d, v in enumerate(a):
                seen = [x for x in a[:d] if x > 0]
                if v == 90 and seen and seen[-1] == 110:
                    crossings.append(d)
                highs.append(len(crossings) if v == 90 else 0)
            self.assertEqual(highs, [v.bit_length() for v in truth])
            self.assertEqual(episodes, len(crossings))
            for s, (lag, burst) in b.SCENES.items():
                with self.subTest(s=s):
                    paths = b.signals(drops, 100, 1, lag, burst)
                    self.assertEqual(
                        paths["pair"],
                        [
                            (d + lag, d)
                            for d in crossings
                            if not burst or (d + 1) % 15 >= 3
                        ],
                    )

    def test_same_episode_not_necessarily_same_amount(self):
        a = [110, 90, 95, 110, 90, -1, 90, 100]
        truth, _, count = b.trace(a, 100, 100)
        self.assertEqual(count, 2)
        self.assertEqual(
            b.evaluate(a, truth, [(2, 1), (5, 4), (6, None), (7, 6)]),
            (3, 1, 2, 3, 0, 3, 1),
        )

    def test_tail_and_delayed(self):
        panel = {(2, 3): [100] + [-1] * 6 + [95, 100, 90, 100, 93, 100, 91, 100, 93]}
        x = b.replay(panel, list(range(16)))
        self.assertEqual(x["counts"]["tail_episodes"], 1)
        self.assertEqual(x["counts"]["episodes"], 4)
        for s in x["results"].values():
            for row in s.values():
                self.assertLessEqual(row["checks"], 1)
        self.assertEqual(x["results"]["now"]["two"]["hit"], 1)
        self.assertEqual(x["results"]["late"]["two"]["hit"], 0)

    def test_reader(self):
        with tempfile.TemporaryDirectory() as folder:
            for month in [10, 11, 12]:
                f = Path(folder) / f"pricecatcher_2024-{month:02d}.csv"
                f.write_text(
                    "date,premise_code,item_code,price\n"
                    + f"2024-{month:02d}-01,1,1,0.32\n" * 2
                    + f"2024-{month:02d}-01,2,1,0.32\n2024-{month:02d}-01,2,1,0.34\n"
                )
            panel, dates, m, daily = b.read(Path(folder), 2024, 4)
            self.assertEqual(dates[-1], 20241231)
            self.assertEqual(list(panel), [(1, 1)])
            self.assertEqual(m["excluded"], 1)
            self.assertEqual(panel[1, 1][0], 32)
            self.assertEqual(sum(daily), 12)

    def test_list_groups(self):
        data = lists.verified()
        rules = data["data"]["2024Q3"]["16"]["policies"]
        self.assertEqual(rules["excess"]["hit"], 48718)
        rules["excess"]["lost"] = 1
        with self.assertRaises(ValueError):
            lists.audit(data, b.verified())

    def test_excess_never_takes_a_reserved_check(self):
        rng = random.Random(912)
        for _ in range(300):
            actions = []
            for sku in range(4):
                start = rng.randrange(12)
                actions.append((start, 0, sku))
                actions.extend((i, 1, sku) for i in range(start, 25, 7))
                actions.extend(
                    (i, 2, sku) for i in range(start, 31, 2) if rng.random() < 0.25
                )
            actions.sort()
            alone, _ = lists.choose(actions, "alone")
            for rule in ("excess", "excess2"):
                selected, p = lists.choose(actions, rule)
                self.assertTrue(alone <= selected)
                if rule == "excess2":
                    self.assertLessEqual(p, 2)
            for rule in lists.RULES:
                chosen, _ = lists.choose(actions, rule)
                prefix, _ = lists.choose([a for a in actions if a[0] < 18], rule)
                self.assertEqual(prefix, {r for r in chosen if r[0] < 18})

    def test_kit(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertIsNone(z.testzip())
            root = Path(__file__).resolve().parents[1]
            self.assertEqual(z.read("실습.html"), kit.page())
            self.assertNotIn(b"href=", kit.page())
            self.assertEqual(kit.PAGE.read_bytes(), kit.page(kit.bundle()))
            self.assertEqual(
                z.read("offerwatch_renew_bank.js"),
                (root / "tools/offerwatch_renew_bank.js").read_bytes(),
            )
            guide = z.read("시작.ko.md").decode()
            ops = [json.loads(s) for s in guide.splitlines() if s.startswith('{"op"')]
            self.assertEqual(
                [p["op"] for p in ops],
                ["start", "offer", "cart", "offer", "cart", "stop"],
            )
            self.assertEqual(json.loads(ops[3]["text"])[1][2], 99000)
