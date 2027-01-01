"""Offline checks for fixed-cap backup semantics and explicit failure cases."""

import unittest
from itertools import product

from optional import catch_renew_tracegap_backup as b


class BackupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = b.compute()
        cls.caps, cls.final, cls.frames, cls.parity, cls.truth, _ = b.checked("first")

    def test_cart_counts_and_all_loss_masks(self):
        self.assertEqual(self.result["requests"], {"public": 12, "guest": 768})
        rows = self.result["lost"]
        self.assertEqual(len(rows), 16)
        for k, pair in rows.items():
            for policy, counts in pair.items():
                with self.subTest(k=k, policy=policy):
                    self.assertEqual(counts["targets"], 94)
                    self.assertEqual((counts["fp"], counts["fn"]), (0, 0))
                    self.assertEqual(counts["tp"] + counts["heldTargets"], 94)
                    self.assertEqual(counts["tp"] + counts["tn"] + counts["held"], 126)
                    if k == "intact" or (len(k) == 1 and policy == "parity"):
                        expected = (94, 32, 0)
                    elif "5" in k:
                        expected = (0, 0, 126)
                    elif k == "2":
                        expected = (2, 2, 122)
                    else:
                        expected = (2, 0, 124)
                    self.assertEqual(
                        (counts["tp"], counts["tn"], counts["held"]), expected
                    )

    def test_independent_exhaustive_completion_oracle(self):
        # Four possible bit pairs under an erase. A high price while held never counts.
        for codes in product([None, 0, 1, 2, 3], repeat=4):
            possible = set()
            for full in product(*(range(4) if c is None else [c] for c in codes)):
                crossed = False
                for pair in full:
                    crossed = pair % 2 == 1 and (crossed or pair >= 2)
                possible.add(crossed)
            expected = (
                "hold" if len(possible) == 2 else "yes" if True in possible else "no"
            )
            self.assertEqual(b.decide(codes), expected, codes)

    def test_exact_erasure_recovery(self):
        for r in b.MIDDLE:
            rows = {k: self.frames[k] for k in b.MIDDLE if k != r}
            recovered = b.recover(rows, self.parity)
            self.assertNotIn(r, rows)
            self.assertEqual(recovered[r], self.frames[r])
            self.assertEqual(len(recovered[r]), 16)
        self.assertEqual(b.recover({}, self.parity), {})

    def test_caps_held_fee_and_withdrawal(self):
        saved = {r: self.frames[r] for r in b.MIDDLE}
        statuses = b.replay(self.caps, self.final, saved)
        self.assertEqual(len(statuses), 63)
        self.assertNotIn("OW-G", statuses)
        self.assertEqual(statuses["OW-C"], "no")
        self.assertEqual(statuses["OW-F"], "yes")
        missing = b.replay(
            self.caps, self.final, {r: p for r, p in saved.items() if r != 3}
        )
        self.assertEqual(missing["OW-C"], "hold")
        self.assertEqual(missing["OW-F"], "yes")
        altered = {**self.final, "OW-A": (100001, True), "OW-F": (100000, False)}
        current = b.replay(self.caps, altered, saved)
        self.assertEqual((current["OW-A"], current["OW-F"]), ("no", "no"))
        with self.assertRaises(ValueError):
            b.replay(
                self.caps,
                self.final,
                saved,
                requested_caps={**self.caps, "OW-A": 100001},
            )

    def test_nonidentifiability_at_a_different_cap(self):
        board = {k: [price, 0, 0, 1, 0] for k, price in self.caps.items()}
        a = {**board, "OW-A": [100001, 0, 0, 1, 0]}
        z = {**board, "OW-A": [100002, 0, 0, 1, 0]}
        self.assertEqual(b.pack(a, self.caps), b.pack(z, self.caps))
        self.assertNotEqual(
            b.sample(a["OW-A"])[0] > 100001, b.sample(z["OW-A"])[0] > 100001
        )
        self.assertEqual(
            b.pack(a, self.caps), b.pack(dict(reversed(list(a.items()))), self.caps)
        )

    def test_checkpoint_cannot_validate_its_inputs(self):
        snapshot = b.checkpoint((r, self.frames[r]) for r in b.MIDDLE)
        self.assertEqual(len(snapshot), 8)
        self.assertEqual(
            b.from_checkpoint(self.caps, self.final, snapshot),
            b.replay(self.caps, self.final, {r: self.frames[r] for r in b.MIDDLE}),
        )
        c = self.result["checkpoint"]
        self.assertEqual(c["intact"]["tp"], 94)
        self.assertEqual(c["staleR3"]["fp"], 2)
        for order in [(2, 4, 5), (3, 2, 4, 5), (2, 3, 4, 5, 5)]:
            with self.assertRaises(ValueError):
                b.checkpoint((r, self.frames[r]) for r in order)

    def test_invalid_input_and_undetected_corruption(self):
        with self.assertRaises(ValueError):
            b.recover({2: b"too short"}, None)
        with self.assertRaises(ValueError):
            b.recover({6: self.frames[6]}, self.parity)
        with self.assertRaises(ValueError):
            b.recover({r: self.frames[r] for r in b.MIDDLE}, bytes(16))
        self.assertEqual(
            self.result["parityFaults"], {"trials": 1024, "anyFp": 126, "anyFn": 464}
        )


if __name__ == "__main__":
    unittest.main()
