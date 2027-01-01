"""Small exhaustive comparison independent of the replay's reverse scan."""

import itertools
import unittest

from optional import catch_renew_branch as br


def trace(first, middle, recent, now):
    return [first, 0, 0, 0, 0, middle, 0, 0, 0, recent, now]


def reference(x, y):
    # Rebuild a forward-only observation ledger. Never enroll a price as proof.
    def evidence(path):
        return [(t, -price) for t, price in enumerate(path) if 0 < t < 10 and price < 0]

    a = evidence(x)
    b = evidence(y)
    foreign = bool(a and x[-1] > 0 and a[-1][1] > x[-1])
    home = bool(b and y[-1] > 0 and b[-1][1] > y[-1])
    borrowed = bool(a and y[-1] > 0 and a[-1][1] > y[-1])
    verified = bool(a and (a[-1][0] in dict(b)) and 0 < y[-1] < dict(b)[a[-1][0]])
    choices = {
        "away": foreign,
        "home": home,
        "borrow": borrowed,
        "recheck": borrowed and foreign,
        "confirm": verified,
        "gated": home and foreign,
        "mid": 5 in dict(b) and 0 < y[-1] < dict(b)[5],
    }
    return home, choices


class BranchTest(unittest.TestCase):
    def test_store(self):
        doc = br.verify()
        self.assertEqual(len(doc["samples"]), 6)
        doc["samples"]["1002_1009"]["total"]["arms"]["borrow"]["miss"] += 1
        with self.assertRaises(ValueError):
            br.validate(doc)

    def test_exhaustive(self):
        data = (-9, -4, 0, 5)
        for am, an, bm, bn in itertools.product(data, repeat=4):
            for p, q in itertools.product((-7, 0, 3, 6), repeat=2):
                a, b = trace(0, am, an, p), trace(5, bm, bn, q)
                goal, expected = reference(a, b)
                row = br.blank()
                br.grade(a, b, row)
                self.assertEqual(row["target"], goal)
                for arm, action in expected.items():
                    z = row["arms"][arm]
                    self.assertEqual(
                        (z["issued"], z["hit"], z["miss"], z["unknown"], z["outside"]),
                        (
                            action,
                            action and goal,
                            goal and not action,
                            action and not q,
                            action and bool(q) and not goal,
                        ),
                    )

    def test_equal_now_not_enough(self):
        row = br.blank()
        br.grade(trace(5, -8, 5, 5), trace(5, 5, 5, 5), row)
        for name in ("away", "borrow", "recheck"):
            self.assertEqual(row["arms"][name]["outside"], 1)
        self.assertEqual(row["arms"]["confirm"]["issued"], 0)
        self.assertEqual(row["arms"]["confirm"]["b_history"], 1)

    def test_stale_normal(self):
        # A real normal at B on panel five was superseded at panel nine.
        row = br.blank()
        br.grade(trace(5, -8, 5, 5), trace(5, -8, -4, 5), row)
        self.assertEqual(row["arms"]["confirm"]["outside"], 1)
        self.assertEqual(row["arms"]["gated"]["issued"], 0)

    def test_exploratory_rule(self):
        total = br.blank()
        strata = {k: br.blank() for k in br.GAPS}
        probes = hits = 0
        for p, q, i, j in itertools.product((-9, 0, 6, 12), repeat=4):
            x = trace(5, 6, i, p)
            y = trace(5, 6, j, q)
            br.grade(x, y, total, strata[br.layout(x, y)])
            goal, decision = reference(x, y)
            if not p or decision["away"]:
                probes += 1
                hits += goal
        self.assertEqual(
            br.rescue({"total": total, "gaps": strata}),
            {"b_checks": probes, "hit": hits, "miss": total["target"] - hits},
        )
        for sample in br.verify()["samples"].values():
            self.assertLessEqual(
                br.rescue(sample)["miss"], sample["total"]["arms"]["gated"]["miss"]
            )

    def test_uncertain(self):
        row = br.blank()
        br.grade(trace(5, -9, 5, 5), trace(5, -7, 0, 0), row)
        self.assertEqual(row["arms"]["away"]["unknown"], 1)
        self.assertEqual(row["arms"]["away"]["outside"], 0)
        self.assertEqual(row["arms"]["recheck"]["issued"], 0)

    def test_quote_and_proof_are_different(self):
        row = br.blank()
        br.grade(trace(5, -8, 5, 4), trace(5, -9, 5, 5), row)
        self.assertEqual(row["arms"]["away"]["wrong_price"], 1)
        self.assertEqual(row["arms"]["borrow"]["other_proof"], 1)
        self.assertEqual(row["arms"]["confirm"]["other_proof"], 0)

    def test_missing(self):
        full = [5] * 11
        gap = full.copy()
        gap[1] = 0
        end = full.copy()
        end[-1] = 0
        self.assertEqual(
            [
                br.layout(*xy)
                for xy in (
                    (end, end),
                    (end, full),
                    (full, full),
                    (gap, full),
                    (full, gap),
                    (gap, gap),
                )
            ],
            list(br.GAPS),
        )
