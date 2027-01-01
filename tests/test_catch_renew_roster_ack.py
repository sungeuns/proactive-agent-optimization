"""Check acknowledgements without relying on process scheduling."""

import unittest

from tests.test_catch_renew_roster import load

next_request = load("try").next_request


class Acknowledgements(unittest.TestCase):
    def test_delayed_prior_retry(self):
        # The first inspect took longer than the relay's 150 ms retry interval.
        for stream in ([1, 2, 2, 3], [1, 1, 2, 2, 3]):
            lines = iter(f"{n}\n".encode() for n in stream)
            first = next_request(lines.__next__, None, False)
            sale = next_request(lines.__next__, first, True)
            revoke = next_request(lines.__next__, sale, False)
            self.assertEqual((first, sale, revoke), (b"1\n", b"2\n", b"3\n"))
            self.assertIsNone(next(lines, None))

    def test_unexpected_signals_are_not_skipped(self):
        for stream in ([3, 3], [1, 1, 2, 2], [1, 2, 3], [2, 1], [0, 2, 2]):
            lines = iter(f"{n}\n".encode() for n in stream)
            with self.assertRaises(ValueError):
                next_request(lines.__next__, b"1\n", True)

    def test_still_requires_the_dropped_signal_to_retry(self):
        for stream in ([1], [2], [1, 2]):
            lines = iter(f"{n}\n".encode() for n in stream)
            with self.assertRaises(StopIteration):
                next_request(lines.__next__, b"1\n", True)
