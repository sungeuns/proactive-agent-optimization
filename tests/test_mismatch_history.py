import itertools
import json
import unittest

from optional import mismatch_history as m


def play(visits, method):
    return m.simulate(visits, 100, method, 140)


class MismatchHistoryTest(unittest.TestCase):
    def test_catchup_helps_when_second_begins_now(self):
        visits = [(90, 90, 1), (140, 110, 0), (110, 95, 2)]
        self.assertEqual(play(visits, "auto"), (3, 0, 0, [1]))
        for mode in ("amount", "second", "catchup"):
            self.assertEqual(play(visits, mode), (4, 0, 1, [1, 2]))

    def test_same_history_harms_when_second_begins_later(self):
        visits = [(90, 90, 1), (140, 110, 0), (110, 110, 0), (90, 90, 2)]
        self.assertEqual(play(visits, "auto"), (4, 0, 0, [1, 2]))
        self.assertEqual(play(visits, "catchup"), (4, 0, 1, [1]))
        self.assertEqual(play(visits, "side"), (4, 0, 0, [1, 2]))

    def test_strict_equality(self):
        for old, now in [(105, 110), (140, 111), (140, 109)]:
            a = [(90, 90, 1), (old, 110, 0), (now, 95, 2)]
            self.assertEqual(play(a, "second")[-1], [1, 2])
            self.assertEqual(play(a, "catchup")[-1], [1])

    def test_base_trigger_is_never_suppressed_on_same_public_value(self):
        for mode in m.MODES:
            self.assertEqual(play([(90, 110, 0), (90, 90, 1)], mode)[-1], [1])

    def test_holes_do_not_reset_or_invent_confirmation(self):
        self.assertEqual(
            m.labels([120, 90, 0, 90, 120, 0, 100], 100), ([0, 1, 0, 1, 0, 0, 2], 2)
        )
        self.assertEqual(
            play([(90, 0, 0), (0, 90, 1), (90, 90, 1)], "auto"), (3, 1, 0, [1])
        )

    def test_no_fifth_cart_or_unsolicited_second(self):
        for seq in itertools.product(
            ((90, 90, 1), (90, 105, 0), (100, 0, 0), (111, 110, 0)), repeat=4
        ):
            for policy in m.MODES:
                count, missing, _, hits = play(seq, policy)
                self.assertLessEqual(count, 4)
                self.assertLessEqual(len(hits), 2)
                self.assertLessEqual(missing, count - 1)

    def test_last_scheduled_slot_only(self):
        seq = [(130, 90, 1), (120, 0, 0)]
        self.assertEqual(play(seq, "last"), (2, 1, 1, []))
        self.assertEqual(play([(130, 90, 1)], "last"), (2, 0, 1, [1]))
        self.assertEqual(
            play([(90, 90, 1), (120, 110, 0), (0, 80, 2)], "last"), (4, 0, 1, [1, 2])
        )
        self.assertEqual(play([(90, 90, 1), (90, 90, 1)], "last"), (2, 0, 0, [1]))

    def test_saved_and_mutation(self):
        d = json.loads(m.OUT.read_bytes())
        m.validate(d)
        d["lag6"]["paired"]["second"]["both_loss"] += 1
        with self.assertRaises(ValueError):
            m.validate(d)
