import json
import random
import unittest
from copy import deepcopy
from hashlib import sha256
from itertools import product

from optional import catch_renew_daybook_retail as retail


def qualify(history, today, initial):
    if len(history) != 7 or min(today, initial) <= 0:
        return False
    return (
        today * 100 <= initial * 95 < history[-1] * 100
        and 100 * (sorted(history)[2] - today) >= 5 * initial
    )


def oracle(panel, days, method):
    """Build independent observed sets by date and compare the sorted third price."""
    tape = {k: [0] * days for k in panel}
    requests = returned = verified = supported = 0
    for store in {k[0] for k in panel}:
        inventory = {k for k in panel if k[0] == store}
        ever = set()
        previous = set()
        for t in range(days):
            day = {k for k in inventory if panel[k][t] > 0}
            allowed = ever if method.startswith("keep") else previous
            if allowed:
                if method in ("items", "keepItems"):
                    requests += len(allowed)
                    observed = day & allowed
                elif method.startswith("first"):
                    requests += 1
                    observed = sorted(day)[: int(method[5:])]
                elif method in ("store", "keepStore"):
                    requests += 1
                    observed = day
                else:
                    width = int(method.lower().split("page")[1])
                    requests += len(range(0, max(1, len(day)), width))
                    observed = day
                returned += len(observed)
                for key in observed:
                    tape[key][t] = panel[key][t]
            previous = day
            ever.update(day)
    for key, row in panel.items():
        initial = next((i for i, p in enumerate(row) if p > 0), days)
        for day in range(initial + 7, days):
            if qualify(tape[key][day - 7 : day], row[day], row[initial]):
                supported += 1
                verified += min(row[day - 7 : day]) > 0
    return {
        "requests": requests,
        "rows": returned,
        "verified": verified,
        "supported": supported,
    }


class Retail(unittest.TestCase):
    def test_independent_daily_tapes(self):
        rng = random.Random(7291301)
        n = 28
        panel = {}
        for shop in (1, 17):
            for code in reversed(range(96)):
                row = [
                    rng.choice([-1, 0, 94, 99, 100, 100, 101, 119, 130])
                    for _ in range(n)
                ]
                row[6:14] = [110, 110, 110, 110, 110, 110, 110, 67]
                panel[(shop, code)] = row
        d = retail.score(panel, n)
        for method, v in d["costs"].items():
            self.assertEqual(v, oracle(panel, n, method), method)

    def test_down_and_up_rounding(self):
        for today, expected in ((96, 0), (95, 1)):
            d = retail.score({(1, 1): [101] * 7 + [today]}, 8)
            self.assertEqual(d["counts"]["eligible"], expected)
        d = retail.score({(1, 1): [101, 100, 100, 100, 100, 100, 101, 95]}, 8)
        self.assertEqual(d["counts"]["entered"], 1)
        self.assertEqual(d["counts"]["eligible"], 0)

    def test_first_day_is_not_an_archive(self):
        row = [100, 80, 80, 100, 100, 100, 100, 95]
        d = retail.score({(1, 1): row}, 8)
        self.assertEqual(d["counts"]["eligible"], 1)
        self.assertTrue(all(v["verified"] == 0 for v in d["costs"].values()))

    def test_empty_calendar_keeps_standing_watch(self):
        d = retail.score({(1, 1): [100, 100, -1, -1, 100]}, 5)
        self.assertEqual(d["emptyStoreDays"], 1)
        self.assertEqual(d["costs"]["store"]["requests"], 2)
        self.assertEqual(d["costs"]["keepStore"]["requests"], 4)
        self.assertEqual(d["costs"]["keepPage20"]["rows"], 2)
        self.assertEqual(d["costs"]["first10"]["rows"], 1)

    def test_another_item_keeps_store_visible(self):
        data = {(1, 1): [100, -1, 100, 100, 100, 100, 100, 95], (1, 3): [80] * 8}
        d = retail.score(data, 8)
        self.assertEqual(d["counts"]["knownYes"], 1)
        self.assertEqual(d["counts"]["eligible"], 0)
        self.assertEqual(d["costs"]["items"]["supported"], 0)
        self.assertEqual(d["costs"]["store"]["supported"], 1)
        self.assertEqual(d["costs"]["keepItems"]["supported"], 1)

    def test_each_store_separate(self):
        data = {(1, 7): [100, -1, 100, 100, 100, 100, 100, 95], (2, 7): [80] * 8}
        d = retail.score(data, 8)
        self.assertEqual(d["costs"]["store"]["supported"], 0)
        self.assertEqual(d["costs"]["keepStore"]["supported"], 1)

    def test_no_yesterday(self):
        data = {(1, 7): [100] * 6 + [-1, 90]}
        d = retail.score(data, 8)
        self.assertEqual(d["counts"]["unresolved"], 1)
        self.assertEqual(d["counts"]["knownYes"], 0)

    def test_each_page_is_required(self):
        for width in retail.WIDTHS:
            panel = {(3, n): [100] * 7 + [95] for n in range(width + 1)}
            d = retail.score(panel, 8)["costs"]
            self.assertEqual(d[f"page{width}"]["requests"], 14)
            self.assertEqual(d[f"page{width}"]["verified"], width + 1)
            self.assertEqual(d[f"first{width}"]["verified"], width)
            self.assertEqual(d[f"first{width}"]["rows"], 7 * width)

    def test_masking_against_individual_recalculation(self):
        for week in product((94, 96, 100), repeat=7):
            truth = qualify(week, 95, 100)
            d = retail.blank()["copy"]
            retail.mask(d, week, 100, 95, week.count(100), truth)
            check = retail.blank()["copy"]
            for i in range(1, 7):
                altered = list(week)
                altered[i] = week[i - 1]
                selected = qualify(altered, 95, 100)
                check["yesterday" if i == 6 else "earlier"][
                    2 * (not truth) + (not selected)
                ] += 1
            self.assertEqual(d, check)

    def test_limits_charge_empty_store_response(self):
        data = {(3, i): [100, -1] for i in range(53)}
        d = retail.score(data, 2)
        self.assertEqual(d["limited"], {str(x): x for x in retail.LIMITS})
        self.assertEqual(d["costs"]["first10"]["requests"], 1)
        self.assertEqual(d["costs"]["page10"]["requests"], 1)
        self.assertEqual(d["costs"]["items"]["rows"], 0)


class Published(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(retail.OUT.read_bytes())

    def test_pins(self):
        retail.validate(self.data)
        self.assertEqual(retail.bank.digest(retail.OUT), retail.PIN)

    def test_followup_reproduces_first_measurement(self):
        base = deepcopy(self.data)
        raw = retail.PLAN.read_bytes().split("\n## 완전한 날짜".encode())[0]
        base["plan"] = sha256(raw).hexdigest()
        for d in base["quarters"].values():
            for m in list(d["costs"]):
                if m.startswith("keep"):
                    del d["costs"][m]
                else:
                    del d["costs"][m]["supported"]
        encoded = (json.dumps(base, indent=2) + "\n").encode()
        self.assertEqual(
            sha256(encoded).hexdigest(),
            "5f237877368797cd2647f04ce462f2615789491a6e768bbdc1f937b5c9c862f8",
        )

    def test_modified_store_total(self):
        changed = deepcopy(self.data)
        changed["quarters"]["2025"]["costs"]["store"]["rows"] -= 1
        with self.assertRaises(ValueError):
            retail.validate(changed)

    def test_modified_source(self):
        changed = deepcopy(self.data)
        changed["months"]["2026"]["sources"][0]["sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            retail.validate(changed)
