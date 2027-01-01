"""Check relay traffic and failures offline, without any seller or push service."""

import sys
import unittest
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from optional import lantern_turn_signal as signal

scale = signal.scale


class SignalReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.book = scale.ledger(scale.evidence.load())

    def test_normal_delivery_and_http_accounting(self):
        for path, changes in (("quiet", 1), ("toggle", 8)):
            for case, wakes in (("poll", 800), ("hint", 100 * changes), ("detail", 1)):
                with self.subTest(path=path, case=case):
                    row = signal.cohort(self.book, "first", path, case)
                    sent = changes if case != "poll" else 0
                    self.assertEqual(
                        row,
                        {
                            "published": sent,
                            "received": 100 * sent,
                            "ignored": 0,
                            "wakes": wakes,
                            "reads": 101 + wakes,
                            "carts": 1,
                            "http": 103 + wakes,
                            "total": 103 + wakes + 101 * sent,
                            "hits": 1,
                            "missed": 0,
                        },
                    )

    def test_independent_registrations_and_identical_public_input(self):
        for path, case in product(scale.PATHS, ("hint", "detail")):
            sent, packets = signal.broadcast(path, case)
            messages = [m for step in packets for m in step]
            self.assertEqual(len(messages), sent)
            for i, payload in messages:
                self.assertEqual(
                    payload, None if case == "hint" else scale.PATHS[path][i]
                )
            for event in scale.EVENTS:
                high = signal.device(self.book, event, path, case, packets, scale.HIGH)
                low = signal.device(self.book, event, path, case, packets, scale.LOW)
                self.assertEqual((high["hits"], low["hits"]), (1, 0))
                self.assertEqual((high["received"], low["received"]), (sent, sent))
                self.assertEqual(high["wakes"], 1 if case == "detail" else sent)
                self.assertEqual(low["wakes"], 0 if case == "detail" else sent)
                self.assertEqual(low["reads"], low["wakes"] + 1)
                self.assertEqual(low["carts"], 0)

    def test_lost_final_message_and_unconditional_timer(self):
        for event, path, high in product(scale.EVENTS, scale.PATHS, (True, False)):
            ceiling = scale.HIGH if high else scale.LOW
            for case in ("loss", "repair", "backup"):
                sent, packets = signal.broadcast(path, case)
                row = signal.device(self.book, event, path, case, packets, ceiling)
                self.assertEqual(row["received"], sent - int(case != "backup"))
                self.assertEqual(row["missed"], int(case == "loss" and high))
                self.assertEqual(row["hits"], int(case != "loss" and high))
                self.assertEqual(row["wakes"], int(case != "loss"))
                self.assertEqual(row["carts"], row["hits"])

    def test_relay_duplicates_stale_payloads_and_actual_policy_changes(self):
        for event, high in product(scale.EVENTS, (True, False)):
            ceiling = scale.HIGH if high else scale.LOW
            for case, wakes, carts, hits, missed in (
                ("copies", high, high, high, 0),
                ("optimistic", 1, high, high, 0),
                ("pessimistic", 0, 0, 0, high),
                ("race", high, high, 0, 0),
            ):
                sent, packets = signal.broadcast("toggle", case)
                row = signal.device(self.book, event, "toggle", case, packets, ceiling)
                self.assertEqual(sent, 8)
                self.assertEqual(row["ignored"], 2 if case == "copies" else 0)
                self.assertEqual(row["received"], sent + row["ignored"])
                self.assertEqual(
                    (row["wakes"], row["carts"], row["hits"], row["missed"]),
                    (wakes, carts, hits, missed),
                )

    def test_exploratory_mixing_topic_filters_unrelated_cap_changes(self):
        for path in scale.PATHS:
            sent, packets = signal.broadcast(path, "topic")
            self.assertEqual((sent, packets), (1, ((),) * 7 + (((8, scale.P2),),)))
            row = signal.cohort(self.book, "better", path, "topic")
            self.assertEqual(
                (row["received"], row["http"], row["total"]), (100, 104, 205)
            )
            self.assertEqual((row["hits"], row["missed"]), (1, 0))

    def test_delayed_positive_signal_does_not_bypass_live_eligibility(self):
        # A stale positive arrives while mixing is still prohibited.
        # The real change can still trigger a later check.
        _, packets = signal.broadcast("quiet", "detail")
        packets = (((1, scale.P2),), *packets[1:])
        row = signal.device(self.book, "better", "quiet", "detail", packets, scale.HIGH)
        self.assertEqual(
            (row["reads"], row["wakes"], row["carts"], row["hits"]), (4, 2, 1, 1)
        )


if __name__ == "__main__":
    unittest.main()
