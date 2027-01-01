"""Check policy reconstruction on controlled calendars and anonymous tables."""

import json
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from types import SimpleNamespace
from unittest import TestCase

from optional import catch_renew_rulerelay_prior as prior

DAYS = [date(2026, 1, 1) + timedelta(days=k) for k in range(15)]


def path(*entries):
    return [
        (DAYS[a], DAYS[b] if b is not None else None, DAYS[c]) for a, b, c in entries
    ]


def offer(start, end, terms):
    return SimpleNamespace(start=DAYS[start], end=DAYS[end], terms=terms)


class PriorTests(TestCase):
    def test_first_two_announcements_are_the_only_inputs(self):
        p = path((1, 4, 2), (5, 7, 5))
        self.assertEqual(prior.windows(DAYS, p), "no_third")
        self.assertEqual(prior.windows(DAYS[:8], p), "outside")
        self.assertEqual(prior.windows(DAYS[:9] + DAYS[10:], p), "no_file")
        for third, status in [
            ((10, 12, 10), "different"),
            ((9, 11, 10), "exact"),
            ((9, 12, 9), "start_only"),
            ((9, None, 9), "ambiguous"),
            ((4, 9, 6), "already_started"),
        ]:
            self.assertEqual(prior.windows(DAYS, p + path(third)), status)
        self.assertEqual(prior.windows(DAYS, path((1, 4, 2), (2, 4, 2))), "ordering")
        self.assertEqual(prior.windows(DAYS, path((1, 4, 2), (2, 6, 4))), "late")

    def test_changes_are_confirmed_with_a_third_observation(self):
        first = {i: offer(0, 9, "A") for i in range(8)}
        second = {i: offer(0, b, "A") for i, b in enumerate((10, 7, 10, 7, 9, 5, 5, 5))}
        third = {i: offer(0, b, "A") for i, b in enumerate((10, 9, 12, 7, 9))}
        third[6] = offer(0, 5, "B")
        third[7] = offer(1, 5, "A")
        data = list(prior.expiry((DAYS[1], first), (DAYS[2], second), (DAYS[4], third)))
        rows = [[*key, n] for key, n in Counter(data).items()]
        strict = prior.correction(rows)
        self.assertEqual(
            (strict["pairs"], strict["verified"], strict["unknown"]), (8, 5, 3)
        )
        self.assertEqual((strict["gain"], strict["loss"], strict["neither"]), (2, 1, 1))
        self.assertEqual((strict["old"], strict["latest"]), (2, 3))
        self.assertEqual(prior.correction(rows, False)["verified"], 6)
        self.assertEqual(prior.correction(rows, before=True), strict)
        self.assertEqual(
            prior.correction([[1, 1, "second", 1, 0, 1, 100]], before=True)["pairs"], 0
        )

    def test_restricted_to_identifiable_current_schedules(self):
        first = {i: offer(0, 6, "X") for i in range(3)}
        second = {0: offer(1, 6, "X"), 1: offer(0, 2, "X"), 2: offer(0, 8, "Y")}
        rows = list(prior.expiry((DAYS[1], first), (DAYS[2], second), (DAYS[3], {})))
        self.assertEqual(rows, [(1, 0, "missing", 0, 1, 4)])
        self.assertEqual(prior.correction([[*rows[0], 1]])["pairs"], 0)

    def test_deduplicate_codes_within_one_campaign_only(self):
        products = prior.Items()
        for k in ("42", "43"):
            products.add(
                {
                    "chainid": "1",
                    "storeid": "2",
                    "promotionid": k,
                    "groups": '[{"itemcode": "000"}, {"itemcode": "555"}, {"itemcode": "555"}]',
                }
            )
        self.assertEqual(len(products), 2)
        self.assertEqual(list(products.values()), [{"555"}, {"555"}])

    def test_frozen_aggregate_and_denominators(self):
        raw = prior.FILE.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), prior.PIN)
        source = json.loads(raw)
        report = prior.summarize(source)
        self.assertEqual(sum(a["days"] for a in report.values()), 69)
        self.assertEqual(
            sum(f[2] for block in source["files"].values() for f in block), 2050900136
        )
        for name, result in report.items():
            block = source["blocks"][name]
            counts = result["strict"]
            verified = [
                (change, kind, n)
                for change, ab, kind, ac, _, _, n in block["edits"]
                if ab and ac and kind in ("first", "second", "neither")
            ]
            self.assertEqual(sum(n for _, _, n in verified), counts["verified"])
            self.assertEqual(
                sum(n for changed, k, n in verified if changed and k == "second"),
                counts["gain"],
            )
            self.assertEqual(
                sum(n for changed, k, n in verified if changed and k == "first"),
                counts["loss"],
            )
            self.assertGreaterEqual(counts["pairs"], result["early"]["pairs"])
            self.assertLessEqual(counts["pairs"], result["relaxed"]["pairs"])
            self.assertEqual(
                result["volume"][0], sum(day[0] for day in block["volume"])
            )
            self.assertEqual(
                result["volume"][1], sum(day[1] for day in block["volume"])
            )
            self.assertEqual(
                result["repeated"], sorted(result["repeated"], reverse=True)
            )

    def test_actual_controls_and_price_restriction(self):
        result = prior.summarize(prior.frozen())
        self.assertEqual(
            [result[name]["future"][2] for name in prior.BLOCKS],
            [705, 42749, 0, 0, 0, 0],
        )
        self.assertEqual(
            [result[name]["repeated"][2:4] for name in prior.BLOCKS],
            [[12, 0], [0, 0], [0, 0], [2, 1], [0, 0], [18, 0]],
        )
        self.assertEqual(
            [result[name]["strict"]["shorter"] for name in prior.BLOCKS],
            [1, 0, 0, 0, 0, 0],
        )
        for row in result.values():
            self.assertEqual(row["strict"]["only_extend"], row["strict"]["latest"])
        self.assertEqual(result["bareket"]["early"]["gain"], 384)
        self.assertEqual(result["bareket"]["strict"]["unknown"], 77)
        self.assertEqual(
            result["city_oct"]["relaxed"]["latest"]
            - result["city_oct"]["relaxed"]["only_extend"],
            7,
        )
        price = prior.priced_check()
        self.assertEqual(sum(x[0] for x in price.values()), 22)
        self.assertEqual(sum(x[1] for x in price.values()), 15)
        self.assertEqual(price["city_new"][2], [82, 260])
