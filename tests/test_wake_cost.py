"""Recheck state transitions and the aggregate wire evidence without CSVs or Node."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import wake_cost as lab
from tools.sale_times import Invalid


def observations(tables, parts=1):
    values = [None]
    for records in lab.oracle(tables, parts):
        values.append(
            {
                "raw": 256 * parts,
                "gzip": 100,
                "blocks": [80] * parts,
                "issued": {
                    mode: {
                        i: (kind, size, 40, set(ids))
                        for i, (kind, size, ids) in messages.items()
                    }
                    for mode, messages in records.items()
                },
            }
        )
    return values


class Cost(unittest.TestCase):
    def test_preflight_requires_all_topics_to_fit_and_avoids_small_cohorts(self):
        rows = {str(n): {"maxBytes": 3500, "minCount": 9} for n in lab.PARTS}
        rows["64"] = {"maxBytes": 3072, "minCount": 4}
        rows["256"] = {"maxBytes": 500, "minCount": 0}
        self.assertIsNone(lab.choose(rows))
        rows["64"]["minCount"] = 5
        self.assertEqual(lab.choose(rows), 64)
        rows["16"]["maxBytes"] = 3072
        self.assertEqual(lab.choose(rows), 16)
        rows["16"]["maxBytes"] = 3073
        self.assertEqual(lab.choose(rows), 64)

    def test_oversize_changes_the_entire_message_to_a_refresh(self):
        items = {str(i): 110 for i in range(350)}
        row = next(lab.oracle([items, {**items, "2": 100}], 1))
        self.assertEqual(row["group"][0][0], "refresh")
        self.assertEqual(row["group"][0][2], [])
        self.assertEqual(row["below"][0][2], ["2"])
        n = row["once"][0][1]
        for size, kind in [(n, "once"), (n - 1, "refresh")]:
            with patch.object(lab, "LIMIT", size):
                candidate = next(lab.oracle([items, {**items, "2": 100}], 1))
                self.assertEqual(candidate["once"][0][0], kind)

    def test_one_approval_for_two_groups_is_debited_once(self):
        x, y = "1-2", "5-7"
        self.assertNotEqual(lab.group(x, 4), lab.group(y, 4))
        tables = [{x: 120, y: 120}] + [{x: 90, y: 80}] * 14
        days = observations(tables, 4)
        answer = lab.replay(tables, days, 4, [x, y], "once", 1)
        self.assertEqual(
            (answer["reads"], answer["requests"], answer["sent"]), (1, 2, 2)
        )
        self.assertEqual((answer["episode"], answer["first"]), (2, 0))
        self.assertEqual((answer["packed"], answer["blocks"]), (100, 160))

    def test_old_packet_can_not_redebit_a_recovered_day(self):
        tables = [{"A": 100, "B": 100, "C": 100} for _ in range(15)]
        tables[1]["A"] = 80
        tables[2]["B"] = 80
        tables[4]["C"] = tables[5]["C"] = 80
        price = lab.replay(
            tables, observations(tables), 1, ["A", "B", "C"], "refresh", 1
        )
        self.assertEqual((price["sent"], price["reads"], price["refused"]), (3, 2, 0))
        self.assertEqual((price["first"], price["episode"], price["ever"]), (1, 2, 2))

    def test_budget_after_two_failed_refreshes_does_not_block_current_prices(self):
        items = {str(i): 110 for i in range(350)}
        tables = [dict(items) for _ in range(15)]
        tables[1]["0"] = 90
        tables[2]["1"] = 90
        tables[3]["2"] = 90
        tables[4] = {"3": 90}
        result = lab.replay(tables, observations(tables), 1, ["2", "3"], "group")
        self.assertEqual(
            (result["fallback"], result["reads"], result["refused"]), (3, 2, 1)
        )
        self.assertEqual(result["first"], 1)

    def test_missing_day_breaks_first_episode_and_last_packet_is_charged(self):
        tables = [{"A": 130, "B": 120} for _ in range(15)]
        tables[1]["A"] = 100
        del tables[2]["A"]
        tables[4]["A"] = tables[5]["A"] = 110
        tables[14]["B"] = 90
        days = observations(tables)
        delayed = lab.replay(tables, days, 1, ["A", "B"], "once", 1)
        self.assertEqual(
            (delayed["sent"], delayed["reads"], delayed["ever"]), (2, 1, 0)
        )
        later = lab.replay(tables, days, 1, ["A", "B"], "below", 1)
        self.assertEqual(
            (later["sent"], later["reads"], later["ever"], later["episode"]),
            (3, 2, 1, 0),
        )

    def test_provenance_no_unpinned_rebuild(self):
        with patch.object(lab, "capture", side_effect=AssertionError):
            data = lab.check()
        self.assertEqual(data["2026-11"]["selected"], 64)
        for month, study in data.items():
            broken = deepcopy(data)
            broken[month]["parts"]["64"]["devices"]["4"]["plans"]["onceLate"][
                "reads"
            ] = 65
            with self.assertRaises(Invalid):
                lab.verify(broken)
            for chosen in ("1", "64"):
                p = study["parts"][chosen]["devices"]["1"]["plans"]
                self.assertLessEqual(p["onceLate"]["reads"], 256)
        data["2026-11"]["parts"]["64"]["devices"]["16"]["plans"]["once"]["gzip"] += 1
        with self.assertRaises(Invalid):
            lab.verify(data)

    def test_reported_sparse_and_dense_costs_include_headers_and_all_delivery_attempts(
        self,
    ):
        data = lab.check()

        def total(width, parts, mode, blocks=False):
            rows = [
                m["parts"][str(parts)]["devices"][str(width)]["plans"][mode]
                for m in data.values()
            ]
            contacts = sum(
                r["sent"] + r["requests" if blocks else "reads"] for r in rows
            )
            body = sum(r["gzip"] + r["blocks" if blocks else "packed"] for r in rows)
            return (
                sum(r["first"] for r in rows),
                sum(r["episode"] for r in rows),
                contacts,
                body,
                body + contacts * 512,
            )

        self.assertEqual(total(1, 1, "group")[:2], (49, 49))
        self.assertEqual(total(1, 1, "daily"), (150, 150, 5376, 65981184, 68733696))
        self.assertEqual(
            total(1, 64, "daily", True), (150, 150, 5376, 2076824, 4829336)
        )
        self.assertEqual(total(1, 64, "once"), (150, 150, 3784, 449535, 2386943))
        self.assertEqual(total(16, 64, "once"), (150, 150, 3414, 405616, 2153584))
        self.assertEqual(total(16, 4, "once"), (150, 150, 1280, 367784, 1023144))
        self.assertEqual(
            [total(w, 64, "onceLate")[1] for w in lab.WIDTHS], [102, 103, 96, 92, 81]
        )
        self.assertEqual(total(16, 64, "fixed")[:3], (9, 65, 48))
