"""Independent calendar, fee, cached publication and local watch checks."""

import copy
import itertools
import json
import unittest
from unittest.mock import patch

from optional import meter_history as m


def mask(days):
    return sum(2 ** (day - 16) for day in days)


def direct(values, arm, median=100, initial=100, bps=10, cap=90):
    # Keep all old observations in this oracle, even omitted rows.
    prior = []
    sale = initial
    days = []
    checked = []
    requested = []
    real = []
    fee = max(1, (bps * median + 50) // 100)
    cache = None
    for i, p in enumerate(values, 16):
        actual = i in (18, 21, 24, 27)
        if (
            arm == "weekly"
            and i in (16, 22, 29)
            or arm == "shift"
            and i in (16, 17, 24)
        ):
            cache = actual
        elif arm == "dayLate":
            cache = i in (19, 22, 25, 28)
        elif arm == "missing":
            cache = i in (21, 24, 27)
        elif arm not in ("weekly", "shift"):
            cache = actual
        if p is None or p >= initial:
            continue
        lo = p + fee if 4 * p < 3 * median else p
        hi = p + fee if 2 * p < 3 * median else p
        enough = 10 * p <= 9 * initial
        if enough and (lo if actual else hi) * 100 <= cap * initial:
            real.append(i)
        if (
            arm in ("signal", "selective", "missing")
            and lo != hi
            and not any(a <= p and b <= lo for a, b in prior)
        ):
            requested.append(i)
        if arm in ("price", "record"):
            emit = arm == "price" or p < sale
            lower = upper = p
        else:
            lower, upper = (
                (lo, hi) if arm == "edges" else (lo, lo) if cache else (hi, hi)
            )
            emit = not any(a <= p and b <= lower for a, b in prior)
        if emit:
            days.append(i)
            if enough and lower * 100 <= cap * initial:
                checked.append(i)
        prior.append((p, upper))
        sale = min(sale, p)
    return mask(real), (mask(days), mask(checked), mask(requested))


class Replay(unittest.TestCase):
    def test_independent_windows(self):
        for short in itertools.product([None, 69, 75, 90, 95, 100], repeat=4):
            values = short + (None,) * 4 + (90, 90, 80, 74, None, 90)
            actual, _, variants = m.trace(100, 10, 90, 100, values)
            for key, row in zip(m.ARMS, variants, strict=True):
                self.assertEqual((actual, row), direct(values, key))

    def test_matching_html_and_json_have_same_unit_rule(self):
        for median, initial in ((9, 12), (11, 20), (100, 175)):
            prices = [initial, 1, median, median + 1] * 3 + [median, initial]
            html = [f"<p>{v}</p>" for v in prices]
            text = json.dumps(prices)
            from_html = tuple(int(s[3:-4]) for s in html)
            for fee, cap in m.CASES.values():
                a = m.trace(median, fee, cap, initial, from_html)
                self.assertEqual(
                    a, m.trace(median, fee, cap, initial, tuple(json.loads(text)))
                )
                for arm, v in zip(m.ARMS, a[2], strict=True):
                    self.assertEqual(
                        (a[0], v), direct(prices, arm, median, initial, fee, cap)
                    )

    def test_skipped_rows_never_consult_the_live_policy(self):
        observations = [(1 << (day - 16), day, 90, 90, 100, True, 90) for day in m.DAYS]
        with patch.object(m, "reduced", wraps=m.reduced) as read:
            ordinary = m.choose("current", observations)
            self.assertEqual(read.call_count, 14)
            read.reset_mock()
            short = m.choose("selective", observations)
            self.assertEqual(
                [args.args[1] for args in read.call_args_list], [16, 17, 18]
            )
            self.assertEqual(ordinary[:2], short[:2])

    def test_late_waiver_suppresses_future_first_chance(self):
        values = (None, None, None, 90, None, 90) + (None,) * 8
        target, _, arms = m.trace(100, 10, 90, 100, values)
        self.assertEqual(target, mask([21]))
        late = arms[m.ARMS.index("dayLate")]
        self.assertEqual(late[0], mask([19]))
        self.assertEqual(m.score(target, late[1]), (0, 0, 1, 1, 0, 0, 1, 1))
        self.assertEqual(arms[m.ARMS.index("selective")][1], target)

    def test_signals_cost_reads_and_one_lost_start_matters(self):
        values = (90,) * 14
        target, _, arms = m.trace(100, 10, 90, 100, values)
        self.assertEqual(target, mask([18, 21, 24, 27]))
        current = arms[m.ARMS.index("signal")]
        lost = arms[m.ARMS.index("missing")]
        self.assertEqual(current[2], mask([16, 17, 18]))
        self.assertEqual(lost[2], mask(range(16, 22)))
        self.assertEqual(m.reads(current[2]), 2)
        self.assertEqual(m.reads(lost[2], True), 3)
        self.assertEqual(m.score(target, lost[1])[:3], (0, 1, 1))

    def test_change_cache_against_each_possible_demand_calendar(self):
        for demands in range(16384):
            for loss in [False, True]:
                dirty = False
                n = 1
                cache = False
                for day in range(16, 30):
                    if day in (18, 19, 21, 22, 24, 25, 27, 28) and not (
                        loss and day == 18
                    ):
                        dirty = True
                    if demands & (1 << (day - 16)):
                        if dirty:
                            cache = day in (18, 21, 24, 27)
                            dirty = False
                            n += 1
                        self.assertEqual(
                            cache, m.reduced("missing" if loss else "signal", day)
                        )
                self.assertEqual(n, m.reads(demands, loss))

    def test_two_batches_share_one_current_policy_read_per_shop(self):
        catalog = {id_: (1, id_) for id_ in range(10)}
        series = [dict.fromkeys(catalog, 100)] + [
            dict.fromkeys(catalog, 90) for _ in range(14)
        ]
        groups = [[(i, None) for i in range(j, j + 5)] for j in [0, 5]]
        with patch.object(m.prior.wake.carry.groups, "assign", return_value=groups):
            result = m.measure("2025-01", catalog, series)
        self.assertEqual(
            (result["stores"], result["groups"], result["signals"]), (1, 2, 8)
        )
        self.assertEqual(result["cases"]["tight"]["reads"], [14, 14, 3, 2, 3])
        self.assertEqual(result["cases"]["tight"]["messages"][6], 4)
        self.assertEqual(result["cases"]["tight"]["rows"][6], 20)

    def test_independent_one_lookup_and_repeat_stop_rule(self):
        for truth, attempt in itertools.product(range(32), repeat=2):
            want = [i for i in range(5) if truth & (1 << i)]
            look = [i for i in range(5) if attempt & (1 << i)]

            def tally(days, want=want):
                ok = next((i for i in days if i in want), None)
                n = days.index(ok) + 1 if ok is not None else len(days)
                return (
                    int(bool(want) and ok == want[0]),
                    int(ok is not None),
                    n,
                    n - int(ok is not None),
                )

            self.assertEqual(m.score(truth, attempt), tally(look) + tally(look[:1]))

    def test_pinned_aggregates_and_data_mutations(self):
        data = json.loads(m.OUT.read_bytes())
        m.verify(data)
        for field in ("metrics", "plan", "bounds", "grid", "total"):
            other = copy.deepcopy(data)
            other[field] = None
            with self.assertRaises(ValueError):
                m.verify(other)
        other = copy.deepcopy(data)
        record = other["months"]["2025-07"]["cases"]["tight"]
        record["performance"]["selective"][0] -= 1
        other["total"] = m.prior.combine(list(other["months"].values()))
        with self.assertRaises(ValueError):
            m.verify(other)
