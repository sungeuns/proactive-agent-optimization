"""Independent item and message accounting. No archived prices or browser needed."""

import itertools
import unittest
from copy import deepcopy

from optional import catch_renew_digest as exp


def reference(paths, recover):
    available = 0
    selected = {name: [] for name in exp.POLICIES}
    truth = {}
    for pos, path in enumerate(paths, 1):
        cap, current = path[0], path[-1]
        candidate = 0 < current <= cap
        last_missing = max((i for i, v in enumerate(path) if v == 0), default=-1)
        last_regular = max(
            (i for i, v in enumerate(path[1:-1], 1) if v < 0), default=-1
        )
        if last_missing >= 0 and (
            not recover or not current or (candidate and last_missing > last_regular)
        ):
            continue
        available += 1
        if not candidate:
            continue
        drop = current < cap
        middle = -path[(len(path) - 1) // 2] > current
        qualifies = last_regular >= 1 and -path[last_regular] > current
        for k, choose in (
            ("price", True),
            ("drop", drop),
            ("middle", middle),
            ("union", drop or middle),
            ("history", qualifies),
            ("local", qualifies),
        ):
            if choose:
                selected[k].append(pos)
        if qualifies:
            truth[pos] = (cap - current, -path[last_regular] - current)
    for entries in selected.values():
        entries.sort(key=lambda i: paths[i - 1][-1] - paths[i - 1][0])
    return available, truth, selected


def paired(paths):
    complete, recovered = exp.blank(), exp.blank()
    ids = exp.add(complete, exp.rank(paths, False))
    exp.add(recovered, exp.rank(paths, True), ids)
    for scope in (complete, recovered):
        exp.finish(scope, len(paths), len(paths[0]) - 1)
    return complete, recovered


class DigestTests(unittest.TestCase):
    def test_rank_all_short_traces(self):
        # Compare both missingness rules at every price in complete order and tie groups.
        paths = [
            (5, *tail) for tail in itertools.product((0, -4, -7, 3, 5, 8), repeat=5)
        ]
        for i in range(0, len(paths), 32):
            group = paths[i : i + 32]
            for recover in (False, True):
                self.assertEqual(exp.rank(group, recover), reference(group, recover))

    def test_same_price_and_truth_are_distinct(self):
        paths = [(8, -10, 8), (8, 8, 8), (8, 7, 6), (8, -9, 6)]
        known, truth, policies = exp.rank(paths, False)
        self.assertEqual(known, 4)
        self.assertEqual(truth, {1: (0, 2), 4: (2, 3)})
        self.assertEqual(policies["price"], [3, 4, 1, 2])
        self.assertEqual(policies["drop"], [3, 4])
        self.assertEqual(policies["middle"], [4, 1])
        self.assertEqual(policies["history"], [4, 1])
        self.assertEqual(policies["union"], [3, 4, 1])

    def test_mixed_message_may_cover_all_and_contain_wrong_rows(self):
        _, score = exp.tally({1: (0, 3), 2: (2, 1)}, [2, 3, 1])
        self.assertEqual(
            (score["messages"], score["clean"], score["mixed"], score["wrong"]),
            (1, 0, 1, 0),
        )
        self.assertEqual(
            (score["covered"], score["all_covered"], score["same_hits"]), (1, 1, 1)
        )
        self.assertEqual((score["hits"], score["outside"]), (2, 1))
        self.assertEqual((score["margin_cents"], score["regular_cents"]), (2, 4))
        with self.assertRaises(ValueError):
            exp.tally({}, [1, 1])

    def test_empty_return_is_not_successful_silence(self):
        for scope in paired([(3, -7, 0)]):
            self.assertEqual(
                (scope["empty"], scope["lists"], scope["known"]), (1, 0, 0)
            )
            row = scope["policies"]["history"]["all"]
            self.assertEqual(row["quiet"], 0)
            self.assertEqual(row["messages"], 0)
        known, _ = paired([(3, 3, 3)])
        self.assertEqual(known["policies"]["history"]["3"]["quiet"], 1)
        self.assertEqual(known["policies"]["price"]["3"]["wrong"], 1)

    def test_prior_normal_never_bridges_a_later_gap(self):
        cases = [
            (8, -12, 0, 7),
            (8, 0, -12, 7),
            (8, 0, -12, 0),
            (8, 0, 0, 9),
            (8, 0, 0, -9),
        ]
        a, b = paired(cases)
        self.assertEqual((a["known"], a["excluded"]), (0, 5))
        self.assertEqual((b["known"], b["excluded"], b["eligible"]), (3, 2, 1))
        self.assertEqual(b["policies"]["history"]["1"]["gap_gain"], 1)
        self.assertEqual(b["policies"]["history"]["1"]["gap_list_gain"], 1)

    def test_new_higher_priority_item_can_displace_existing_hit(self):
        a, b = paired([(7, 7, -10, 7), (7, 0, -9, 2)])
        self.assertEqual((a["eligible"], b["eligible"]), (1, 2))
        one = b["policies"]["history"]["1"]
        self.assertEqual((one["gap_gain"], one["gap_loss"]), (1, 1))
        self.assertEqual((one["gap_list_gain"], one["gap_list_loss"]), (0, 0))
        two = b["policies"]["history"]["2"]
        self.assertEqual((two["gap_gain"], two["gap_loss"]), (1, 0))
        self.assertEqual(
            (two["added_checks"], two["added_hits"], two["saved_messages"]), (1, 1, 1)
        )

    def test_reaching_the_same_list_need_not_mean_same_item(self):
        # Middle observes no normal for 1. It chooses 2, displaced by history at k=1.
        a, _ = paired([(8, 7, -11, 3), (8, -10, -10, 5)])
        row = a["policies"]["middle"]["1"]
        self.assertEqual((row["history_gain"], row["history_loss"]), (1, 1))
        self.assertEqual((row["history_list_gain"], row["history_list_loss"]), (0, 0))

    def test_legacy_tickets_and_32_product_ceiling(self):
        panels = [
            {str(k): 10 for k in range(534)},
            {str(k): -15 for k in range(380)},
            {str(k): 9 - (k % 3) for k in range(490)},
        ]
        old, _ = exp.n.audit_panel(panels, 2)
        result = exp.window(panels, 2, 2, old)
        self.assertEqual(result["enrolled"], 512)
        first = result["complete"]
        self.assertEqual(first["eligible"], old["totals"]["eligible"])
        self.assertEqual(first["policies"]["history"]["all"]["hits"], first["eligible"])
        self.assertEqual(first["intermediate_checks"]["middle"], 512)
        self.assertEqual(first["intermediate_checks"]["history"], 0)
        old["tickets"][0][-1] = 0
        with self.assertRaises(ValueError):
            exp.window(panels, 2, 2, old)

    def test_one_digest_per_list_across_caps(self):
        scope = exp.blank()
        for count in (0, 1, 2, 3, 4, 5, 6, 32):
            paths = [(5, -8, 5)] * count + [(5, 5, 5)] * (32 - count)
            exp.add(scope, exp.rank(paths, False))
        exp.finish(scope, 256, 2)
        exp.validate_scope(scope, scope, 256, 2)
        for key, cap in exp.CAPS.items():
            row = scope["policies"]["history"][key]
            self.assertEqual(row["messages"], 7)
            self.assertEqual(
                row["hits"], sum(min(i, cap) for i in (1, 2, 3, 4, 5, 6, 32))
            )
            self.assertEqual(row["outside"], 0)
            self.assertEqual(row["margin_cents"], 0)
            self.assertEqual(row["regular_cents"], 3 * row["hits"])

    def test_pinned_results_and_null_windows(self):
        document = exp.verify()
        for gap in ("10", "14"):
            first = document["groups"]["schedule"][gap]["complete"]
            self.assertEqual((first["lists"], first["eligible"]), (0, 0))
            self.assertGreater(first["empty"], 0)
        run = document["groups"]["supplement"]["7"]
        self.assertEqual(run["complete"]["eligible"], 1488)
        self.assertEqual(run["recovered"]["eligible"], 2148)
        row = run["complete"]["policies"]["price"]["3"]
        self.assertEqual((row["hits"], row["outside"], row["mixed"]), (1037, 101, 80))

    def test_validation_rejects_invalid_aggregates(self):
        original = exp.verify()["groups"]["supplement"]["7"]["complete"]
        for key in (
            "outside",
            "all_covered",
            "history_gain",
            "added_checks",
            "sizes",
            "covered",
            "mixed",
            "quiet",
        ):
            scope = deepcopy(original)
            row = scope["policies"]["price"]["3"]
            if key == "sizes":
                row[key] = {"0": 2}
            else:
                row[key] += 10000
            with self.assertRaises(ValueError):
                exp.validate_scope(scope, scope, 13824, 7)
