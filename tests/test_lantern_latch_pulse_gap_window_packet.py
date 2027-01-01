import unittest
from itertools import product

from optional import lantern_latch_pulse_gap_window_packet as p


def trial(edits):
    row = p.blank()
    p.week(row, edits, [(78, 82)], [80])
    return row


class PricedPacket(unittest.TestCase):
    def test_strict_boundary(self):
        r = trial([(1, 0, 90, 80)])
        for ms, pair in r["delays"].items():
            model = pair["packet"]
            self.assertEqual(model["local"], int(int(ms) < 870))
            self.assertEqual(model["requests"], 1 + int(int(ms) >= 870))
            self.assertEqual(model["strict"], 1)
            self.assertEqual(pair["always"]["fresh"], 1)
            self.assertEqual(pair["always"]["operations"], 3)
            self.assertEqual(model["with_origin"], model["operations"] + 1)

    def test_queued_and_unseen_updates(self):
        path = ([1, 9003, 9007], [90, 80, 90, 80])
        self.assertEqual(p.quote(path, 9006500), (80, 9008000))
        self.assertEqual(
            p.quote(([1, 9003], [90, 80, 90]), 9006500), p.quote(path, 9006500)
        )
        # The quote is 1.5s from an upward edit. A fresh read still cannot
        # meet the display deadline. Later the old price is already gone.
        row = trial([(1, 0, 90, 80), (9003, 0, 80, 90)])
        for ms in ("500", "10000"):
            r = row["delays"][ms]["packet"]
            self.assertEqual((r["requests"], r["fresh"], r["local"]), (2, 0, 0))

    def test_duplicate_origin_and_expired(self):
        old = trial([(1, 0, 90, 80), (5, 0, 80, 90)])
        self.assertEqual(old["useful"], 0)
        self.assertEqual(old["delays"]["500"]["always"]["requests"], 1)
        returned = trial([(1, 0, 90, 80), (5, 0, 80, 90), (6, 0, 90, 80)])
        self.assertEqual((returned["episodes"], returned["useful"]), (2, 1))
        self.assertEqual(returned["delays"]["500"]["packet"]["strict"], 1)
        # A subsequent public drop within the same episode is not a new entry.
        same = trial([(1, 0, 90, 80), (10000, 0, 80, 78)])
        self.assertEqual((same["sent"], same["useful"]), (2, 1))

    def test_late_packet_refetch_can_only_award_new_origin_once(self):
        r = trial([(1, 0, 90, 80), (9004, 0, 80, 90), (9008, 0, 90, 80)])
        at = r["delays"]["10000"]["packet"]
        self.assertEqual((at["local"], at["fresh"], at["requests"]), (0, 1, 2))
        # No credit when publication is at the close.
        end = trial([(p.WEEK - 5, 0, 90, 80)])["delays"]["0"]["packet"]
        self.assertEqual((end["timely"], end["requests"], end["operations"]), (0, 1, 2))

    def test_rechecks_are_capped_but_a_certified_local_price_needs_no_read(self):
        edits = []
        for j in range(57):
            t = 1 + j * 10000
            edits.extend([(t, 0, 90, 80), (t + 9100, 0, 80, 90)])
        row = trial(edits)
        self.assertEqual(row["sent"], 57)
        fast = row["delays"]["500"]["packet"]
        slow = row["delays"]["870"]["packet"]
        self.assertEqual((fast["local"], fast["requests"]), (57, 1))
        self.assertEqual(
            (slow["fresh"], slow["requests"], slow["skipped"]), (56, 57, 1)
        )
        self.assertEqual(slow, row["delays"]["870"]["always"])

    def test_pinned_aggregates(self):
        doc = p.read()
        for years, n in product((p.MAIN, p.EXTRA), p.SIZES):
            r = p.totals(doc, n, years)
            self.assertEqual(r["target"], 22398 if years == p.MAIN else 2684)
            for d, pair in r["delays"].items():
                a = pair["packet"]
                self.assertEqual(a["operations"], r["sent"] + a["requests"])
                self.assertEqual(a["with_origin"], a["operations"] + r["sent"])
                if int(d) >= 870:
                    self.assertEqual(a, pair["always"])
