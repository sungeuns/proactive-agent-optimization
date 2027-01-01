import copy
import unittest

from optional import catch_renew_blindspot as v


class Blindspot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = v.read()

    def test_rebuild(self):
        v.audit(self.doc)

    def test_frozen_prior_to_followup(self):
        before = copy.deepcopy(self.doc)
        self.assertEqual(before.pop("posthoc"), ["recent", "recentstock", "drop"])
        del before["results"]["drop"], before["example"]["drop"]
        for title, groups in before["results"].items():
            for group in groups.values():
                del group["recent"], group["recentstock"]
            examples = before["example"][title]
            before["example"][title] = {
                k: examples[k]
                for k in (
                    "trust",
                    "probe",
                    "learn",
                    "fill",
                    "stock",
                    "stockfill",
                    "rates",
                )
            }
        self.assertEqual(
            v.digest(v.encode(before)),
            "0c2da05b5ade6bd7fc383d9829f9a852a5e73b58a2fa5ac39229f2d9b1ca128d",
        )

    def test_private_and_public_evidence(self):
        self.assertEqual(len(v.MASKS), 36)
        self.assertEqual(
            self.doc["measured"],
            [
                {"rejected": 506, "within": 253, "over": 521},
                {"rejected": 514, "within": 256, "over": 510},
            ],
        )
        for i, d in enumerate(self.doc["raw"]):
            self.assertEqual(v.validate(d, i), self.doc["measured"][i])
            for zone in [0, 1]:
                episodes = v.frames(d, zone)
                for row in episodes:
                    self.assertEqual(sum((r[0]).bit_count() for r in row), 3)
                    self.assertEqual(sum((r[1]).bit_count() for r in row), 3)
                    self.assertTrue(all((r[2] & r[5]) == r[3] for r in row))
        for edit in ("bill", "rate", "held", "order", "time", "guest"):
            d = copy.deepcopy(self.doc["raw"][0])
            first = d["rows"][0]
            if edit == "bill":
                first["guest"][1][1][4][-1] -= 1
            elif edit == "rate":
                first["state"]["rates"][0][4] = 4000
            elif edit == "held":
                first["state"]["item"][1][-1] = 0
            elif edit == "order":
                d["end"][0] = 1
            elif edit == "time":
                first["guest"][1][0] = 0
            else:
                first["guest"][0][1][0] = [201, 95000, 4000, 99000]
            with self.assertRaises(ValueError):
                v.validate(d, 0)

    def test_no_private_lookahead(self):
        for method in v.METHODS:
            episodes = v.frames(self.doc["raw"][0], 0)
            original = []
            v.walk(episodes, method, 2, 0x33, 0, trace=original)
            # Change only private replies of unqueried products. Selection must be identical.
            changed = []
            for n, episode in enumerate(episodes):
                rows = []
                for j, (free, down, stock, ok, start, cheap) in enumerate(episode):
                    pick = original[9 * n + j][3]
                    rows.append((free, down, stock, ok ^ (255 ^ pick), start, cheap))
                changed.append(rows)
            alternate = []
            v.walk(changed, method, 2, 0x33, 0, trace=alternate)
            self.assertEqual([r[:-1] for r in original], [r[:-1] for r in alternate])

    def test_all_paths_respect_budget_and_dedup(self):
        profiles = [v.frames(d, 0) for d in self.doc["raw"]]
        for title, cases in self.doc["example"].items():
            episodes = profiles[int(title != "primary")]
            for method, trace in cases.items():
                self.assertEqual(len(trace), 72)
                seen = [0] * 8
                for r, t, push, picked, hit, learned, available in trace:
                    _free, _down, stock, ok, onset, cheap = episodes[r][t - 1]
                    self.assertFalse(seen[r] & picked)
                    self.assertLessEqual(
                        picked.bit_count(), 8 if method == "unlimited" else 2
                    )
                    self.assertEqual(hit, picked & available)
                    self.assertEqual(ok, available)
                    if method in ("stock", "stockfill", "rates", "recentstock"):
                        self.assertFalse(picked & ~stock)
                    if method == "rates":
                        self.assertFalse(picked & ~cheap)
                    if method in ("trust", "complete"):
                        self.assertFalse(learned)
                    self.assertEqual(push & ~onset, 0)
                    seen[r] |= hit

    def test_costs_and_independent_reversal(self):
        for conditions in self.doc["results"].values():
            for budget, items in conditions.items():
                for method, s in items.items():
                    self.assertLessEqual(
                        s["tries"],
                        144 * (8 if method == "unlimited" else int(budget)) * v.RUNS,
                    )
                    self.assertEqual(s["hits"], s["early"] + s["later"])
                    self.assertEqual(s["hits"], s["stock"] + s["fare"])
                    self.assertEqual(s["tries"], s["hits"] + s["rejects"] + s["over"])
                    self.assertLessEqual(s["first"], s["hits"])
                    self.assertEqual(s["false_promoted"], 0)
                    self.assertLessEqual(s["hits"], 96 * v.RUNS)
                self.assertEqual(items["unlimited"]["first"], 96 * v.RUNS)
                self.assertEqual(items["rates"]["tries"], items["rates"]["hits"])
            pairs = conditions["2"]
            self.assertEqual(pairs["fill"]["tries"], pairs["learnfill"]["tries"])
            self.assertLess(pairs["recent"]["tries"], pairs["fill"]["tries"])
            self.assertGreater(pairs["recent"]["hits"], pairs["fill"]["hits"])
        results = self.doc["results"]
        for title in ("primary", "replica"):
            fixed = results[title]["2"]
            self.assertGreater(fixed["learnfill"]["hits"], fixed["fill"]["hits"])
        switched = results["changed"]["2"]
        self.assertLess(switched["learnfill"]["hits"], switched["fill"]["hits"])
        self.assertGreater(switched["learnfill"]["obsolete"], 0)
        self.assertLess(
            results["drop"]["4"]["recent"]["hits"], results["drop"]["4"]["fill"]["hits"]
        )

    def test_invalid_parameters(self):
        for args in [
            ("n/a", 1, 0x33, 0),
            ("trust", 8, 0x33, 0),
            ("stock", 1, 0, 0),
            ("rates", 2, 0x33, 8),
        ]:
            with self.assertRaises(ValueError):
                v.walk((), *args)

    def test_paired_masks_include_losses(self):
        # Explicitly join both profiles by their shared stock omissions.
        from itertools import product

        four = [3, 5, 6, 9, 10, 12]
        for name, store, swap, wins, ties in [
            ("primary", 0, False, 1166, 118),
            ("replica", 1, False, 1320, 148),
            ("changed", 1, True, 1, 1),
            ("drop", 1, "drop", 17, 21),
        ]:
            data = self.doc["results"][name]["2"]
            lanes = [v.frames(self.doc["raw"][store], z) for z in range(2)]
            changes = []
            for offset in range(8):
                delta = {}
                for m, z in product(v.MASKS, range(2)):
                    trained = v.walk(lanes[z], "learnfill", 2, m, offset, swap)
                    flat = v.walk(lanes[z], "fill", 2, m, offset, swap)
                    self.assertEqual(trained[6], flat[6])
                    delta[m, z] = trained[0] - flat[0]
                for a, b, c in product(four, repeat=3):
                    changes.append(delta[a | b << 4, 0] + delta[a | c << 4, 1])
            self.assertEqual(len(changes), 1728)
            self.assertEqual(
                sum(changes), data["learnfill"]["hits"] - data["fill"]["hits"]
            )
            self.assertEqual(
                (sum(n > 0 for n in changes), changes.count(0)), (wins, ties)
            )

    def test_clairvoyant_bound_by_enumerating_private_subsets(self):
        # Upper bound, unavailable to the tested selectors. Enumerate feasible
        # successful SKU sets after each tick using the sealed guest carts.
        for i, raw in enumerate(self.doc["raw"]):
            for cap in (1, 2, 4):
                total = 0
                for zone in range(2):
                    for episode in v.frames(raw, zone):
                        feasible = {0}
                        for frame in episode:
                            ok = frame[3]
                            picks = [
                                p
                                for p in range(256)
                                if p & ~ok == 0 and p.bit_count() <= cap
                            ]
                            feasible = {past | p for p in picks for past in feasible}
                        total += max(x.bit_count() for x in feasible)
                self.assertEqual(total, 96 if cap > 1 else 92 - i)
