import json
import unittest
from unittest.mock import patch

from tools import offerwatch_renew_changepass as cp
from tools import offerwatch_renew_changepass_patch as delta


def sample(n=4, bits="a"):
    skus = [f"S{i}" for i in range(n)]
    return {
        "base": {"scope": "v1", "skus": skus, "seq": 1, "at": 100, "until": 9000},
        "head": {"scope": "v1", "seq": 3, "at": 200},
        "signal": {
            "scope": "v1",
            "from": 1,
            "to": 3,
            "through": 200,
            "bits": bits,
            "complete": True,
        },
        "watch": skus[::-1],
    }


class Plan(unittest.TestCase):
    def test_little_endian_every_position(self):
        for width in range(1, 65):
            for i in range(width):
                req = sample(width, f"{1 << i:0{(width + 3) // 4}x}")
                d = cp.plan(req, now=200)
                self.assertEqual(d["verify"], [f"S{i}"])
                self.assertEqual(d["reuse"], [k for k in req["watch"] if k != f"S{i}"])

    def test_subset_in_local_order(self):
        req = sample()
        req["watch"] = ["S3", "S0", "S1"]
        self.assertEqual(
            cp.plan(req, now=200),
            {
                "state": "ready",
                "why": "matched",
                "verify": ["S3", "S1"],
                "reuse": ["S0"],
            },
        )

    def test_without_watch_context(self):
        for watch in [
            None,
            0,
            False,
            [],
            [1],
            ["가"],
            [".bad"],
            ["a\n"],
            ["a", "A"],
            ["S0", "S0"],
            ["a" * 65],
            ["x" + str(i) for i in range(65)],
        ]:
            self.assertEqual(cp.plan(dict(sample(), watch=watch), now=200), cp.HOLD)
        self.assertEqual(cp.plan(dict(sample(), bonus=1), now=200), cp.HOLD)
        self.assertEqual(cp.plan({}, now=200), cp.HOLD)

    def fallback(self, req, now=200):
        self.assertEqual(
            cp.plan(req, now=now),
            {"state": "ready", "verify": req["watch"], "reuse": [], "why": "fallback"},
        )

    def test_unavailable(self):
        for part in ["base", "signal", "head"]:
            for value in [None, [], 42, {}, True, "ok"]:
                self.fallback({**sample(), part: value})
        self.fallback(dict(sample(), watch=["outside"]))

    def test_bad_coverage(self):
        for field, values in {
            "scope": ["v2", None],
            "from": [True, 0, 2],
            "to": [False, 1, 2, 4],
            "through": [201, 199, True],
            "complete": [False, 1, None, "true"],
        }.items():
            for v in values:
                req = sample()
                req["signal"][field] = v
                self.fallback(req)
        for key in ("base", "head", "signal"):
            req = sample()
            req[key]["ignored"] = False
            self.fallback(req)

    def test_bits(self):
        for bad in ["A", "+1", "0a", "", None, "0x01", "0\n", "１", "g", 10, True]:
            self.fallback(sample(4, bad))
        self.fallback(sample(5, "20"))
        self.fallback(sample(64, "0"))
        self.fallback(sample(1, "2"))

    def test_same_revision(self):
        req = sample(2, "0")
        req["base"].update(seq=3, at=200)
        req["signal"].update({"from": 3})
        self.assertEqual(cp.plan(req, now=200)["verify"], [])
        req["signal"]["bits"] = "1"
        self.fallback(req)
        req["signal"]["bits"] = "0"
        req["base"]["at"] = 199
        self.fallback(req)

    def test_must_advance_both(self):
        req = sample()
        for at in (200, 201, True):
            req["base"]["at"] = at
            self.fallback(req)
        self.fallback(dict(sample(65, "0" * 17), watch=["S0"]))

    def test_time_edges(self):
        for now in (199, 3200, 3201, False, 200.0, cp.MAX + 1):
            self.fallback(sample(), now)
        self.assertEqual(cp.plan(sample(), now=3199)["why"], "matched")
        req = sample()
        req["base"]["until"] = 201
        self.assertEqual(cp.plan(req, now=200)["why"], "matched")
        self.fallback(req, 201)

    def test_strict_json(self):
        raw = json.dumps(sample()).encode()
        with patch.object(cp.time, "time_ns", return_value=200000000):
            self.assertEqual(cp.read(raw), cp.plan(sample(), now=200))
            for bad in [
                raw + raw,
                raw + b" " * 65536,
                b"\xff",
                b"[" * 1024 + b"]" * 1024,
                raw.replace(b'"seq": 1', b'"seq": 0,"seq": 1'),
                raw.replace(b"200", b"NaN"),
                raw.replace(b"200", b"Infinity"),
            ]:
                self.assertEqual(cp.read(bad), cp.HOLD)

    def test_lying_source_is_not_detected(self):
        # Matching timestamps alone cannot prove the seller included every fee.
        req = sample(bits="0")
        self.assertEqual(cp.plan(req, now=200)["reuse"], req["watch"])
        self.fallback(dict(req, signal=None))


class Quotes(unittest.TestCase):
    def setUp(self):
        self.req = sample()
        self.saved = {"S0": 91000, "S2": 90000}
        self.row = [96000, 4000, 1, 1, 0]
        self.rows = [[1, self.row], [3, [91000, 4000, 0, 1, 1]]]
        self.msg = {"signal": self.req["signal"], "changes": self.rows}

    def amounts(self, full=False, now=200):
        r = self.req
        return delta.amounts(
            r["base"], r["head"], r["watch"], self.saved, self.msg, now=now, full=full
        )

    def test_amount_fee_and_held(self):
        self.assertEqual(
            self.amounts(), {"S3": None, "S2": 90000, "S1": 100001, "S0": 91000}
        )
        self.row[4] = 2
        self.assertIsNone(self.amounts()["S1"])

    def test_off_watch_missing(self):
        self.req["watch"] = ["S0", "S1"]
        self.assertEqual(self.amounts(), {"S0": 91000, "S1": 100001})
        self.rows.pop()
        self.assertIsNone(self.amounts())

    def test_indices(self):
        for bad in [True, -1, 0, 2, 3, 4, None, 1.0]:
            self.rows[0][0] = bad
            self.assertIsNone(self.amounts())

    def test_rows(self):
        for malformed in [
            1,
            None,
            [],
            [0, 0, 0, 1, 0],
            [1, 2, 3, 4],
            [1, 2, 3, 4, 5, 6],
        ]:
            self.rows[0][1] = malformed
            self.assertIsNone(self.amounts())
        for i in range(5):
            for bad in (True, 0.5, -1, 10**9 + 1, "2"):
                row = self.row.copy()
                row[i] = bad
                self.rows[0][1] = row
                self.assertIsNone(self.amounts())

    def test_prior_required(self):
        del self.saved["S0"]
        self.assertIsNone(self.amounts())
        for bad in [None, False, -1, 0, "1", 3000000001]:
            self.saved["S0"] = bad
            self.assertIsNone(self.amounts())

    def test_board_and_scope(self):
        self.msg = {"head": dict(self.req["head"]), "rows": [self.row] * 4}
        self.saved = {}
        self.assertEqual(self.amounts(True), dict.fromkeys(self.req["watch"], 100001))
        self.assertIsNone(self.amounts())
        self.assertIsNone(self.amounts(True, 3200))
        self.msg["head"]["scope"] = "other"
        self.assertIsNone(self.amounts(True))
        self.msg["head"] = self.req["head"]
        self.msg["rows"].pop()
        self.assertIsNone(self.amounts(True))

    def test_expired_and_missing(self):
        self.assertIsNone(self.amounts(now=3200))
        self.msg["signal"]["complete"] = False
        self.assertIsNone(self.amounts())
        self.msg = None
        self.assertIsNone(self.amounts())
