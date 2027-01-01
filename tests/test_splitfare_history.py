"""Independent checks for retained originals and access decisions."""

import json
import unittest
from itertools import product

from optional import splitfare_history as s

Offer = s.previous.Offer


def choice(rows, t, blocked, fee):
    options = []
    for row in rows:
        if row.start <= t < row.end and row.key not in blocked:
            net = 110000 - row.amount
            total = net + (fee if net < 100000 else 0)
            if total < 110000:
                options.append((total, -row.end, row.key))
    if not options:
        return None
    total, _, code = min(options)
    return (total, code)


class SplitHistory(unittest.TestCase):
    def test_keep_original_window_even_when_rank_changes(self):
        tied = Offer(4, 0, 5, 10000)
        a = Offer(1, 0, 3, 10000)
        b = Offer(2, 0, 3, 10000)
        c = Offer(3, 0, 4, 9000)
        higher = Offer(5, 0, 2, 11000)
        self.assertEqual(s.bands([a, b, c, tied, higher]), ((tied, a), (higher,)))
        kept = s.retain((b, c, tied, a, higher))
        self.assertEqual(kept, (c, tied, a, higher))
        self.assertIn(c, kept)
        self.assertEqual(s.retain([]), ())

    def test_do_not_discard_loss_maker(self):
        tiny = Offer(1, 0, 3, 11000)
        self.assertGreater(s.price(tiny, 12000), s.LIST)
        self.assertEqual(s.retain([tiny]), (tiny,))
        self.assertIsNone(s.winner([tiny], set(), 12000))
        self.assertEqual(s.winner([tiny], set(), 0), (99000, 1))

    def test_every_exclusion_mask_in_both_bands(self):
        rows = [
            Offer(1, 0, 5, 10000),
            Offer(2, 0, 5, 9999),
            Offer(3, 0, 5, 9998),
            Offer(4, 0, 5, 18000),
            Offer(5, 0, 5, 18000),
            Offer(6, 0, 5, 17000),
            Offer(7, 1, 4, 10000),
            Offer(8, 2, 3, 20000),
        ]
        kept = s.retain(rows)
        self.assertLess(len(kept), len(rows))
        changed = 0
        for t, mask in product(range(6), range(256)):
            blocked = {o.key for o in rows if mask & (1 << (o.key - 1))}
            shown = tuple(o for o in kept if o.start <= t < o.end)
            leads = s.bands(shown)
            ask = s.unsure(leads, blocked, True)
            if len(blocked) <= 1:
                self.assertFalse(ask)
            for fee in (0, 6000, 12000, 18000, 20000):
                gold = choice(rows, t, blocked, fee)
                self.assertEqual(
                    gold,
                    s.restored((o for o in rows if o.start <= t < o.end), blocked, fee),
                )
                proposed = s.winner(shown, blocked, fee)
                self.assertEqual(proposed, choice(kept, t, blocked, fee))
                if gold != proposed:
                    changed += 1
                    self.assertTrue(ask)
                lower = s.lower_bound(leads, blocked, fee) if ask else None
                slot = s.Hour(gold, None, None, proposed, ask, lower)
                for cap in (92000, 99000, 100000, 101000, 107000):
                    _, local = s.local_only((slot,), (0,), cap)
                    if not local:
                        self.assertEqual(
                            gold if gold and gold[0] <= cap else None,
                            proposed if proposed and proposed[0] <= cap else None,
                        )
        self.assertGreater(changed, 0)

    def test_no_query_if_complete_or_only_one_in_band(self):
        free = Offer(1, 0, 1, 10000)
        paid = Offer(2, 0, 1, 11000)
        third = Offer(3, 0, 1, 12000)
        self.assertFalse(s.unsure(s.bands([free, paid]), {1, 2}, True))
        self.assertFalse(s.unsure(s.bands([free, paid, third]), {2, 3}, False))
        self.assertTrue(s.unsure(s.bands([free, paid, third]), {2, 3}, True))

    def test_equal_bound_and_after_success(self):
        candidate = (100000, 1)
        clear = s.Hour(
            candidate, candidate, candidate, candidate, False, None, candidate
        )
        tie = s.Hour(
            candidate, candidate, candidate, candidate, True, 100000, candidate
        )
        self.assertEqual(s.local_only([tie], (0,), 100000), (True, True))
        self.assertEqual(s.local_only([tie], (0,), 99999), (True, False))
        self.assertEqual(
            s.trial([clear, tie], (0, 1), 100000)[:3], (True, False, False)
        )
        self.assertEqual(s.trial([clear, tie], (0,), 100000)[:3], (False, False, False))

    def test_all_96_seller_outputs_against_hourly_ranking(self):
        for n, group in product((4, 64, 512), range(32)):
            rows = s.previous.offers(group, n)
            selected = set()
            for t in range(48):
                live = sorted(
                    (o for o in rows if o.start <= t < o.end),
                    key=lambda o: (-o.amount, -o.end, o.key),
                )
                selected.update([o.key for o in live if o.amount <= 10000][:2])
                selected.update([o.key for o in live if o.amount > 10000][:2])
            self.assertEqual(
                s.retain(rows), tuple(o for o in rows if o.key in selected)
            )

    def test_pinned_output_and_costs(self):
        blob = s.TARGET.read_bytes()
        self.assertEqual(s.canonical(s.report()), blob)
        data = json.loads(blob)["samples"]
        self.assertEqual(
            sum(
                len(x["contexts"]) for sample in data.values() for x in sample.values()
            ),
            90,
        )
        for sample in data.values():
            for row in sample.values():
                once = row["once"]
                for case, d in row["contexts"].items():
                    self.assertEqual(d["rawFirst"], d["withFallbackExact"])
                    self.assertEqual(
                        d["sharedBytes"], once["keptBytes"] + d["sharedExtraBytes"]
                    )
                    self.assertLessEqual(d["sharedExtraBytes"], d["unsharedExtraBytes"])
                    self.assertLessEqual(d["sharedBytes"], d["allHoursBytes"])
                    if case.endswith(("-none", "-single")):
                        self.assertEqual(d["fallbackProducts"], 0)
        dense = data["nov10"]["512"]
        raw = dense["once"]["rawBytes"]
        self.assertGreater(raw, 10 * dense["once"]["keptBytes"])
        self.assertGreater(dense["contexts"]["6000-even"]["sharedBytes"], raw)
        self.assertLess(raw, 10 * dense["contexts"]["6000-tenth"]["sharedBytes"])
        self.assertEqual(dense["contexts"]["12000-none"]["globalPair"]["higher"], 1173)
