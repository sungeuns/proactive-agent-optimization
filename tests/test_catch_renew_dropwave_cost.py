"""Anonymous burst estimates, CLI boundaries and independent event simulation."""

import io
import itertools
import json
import subprocess
import sys
import unittest
from pathlib import Path

from tools import offerwatch_renew_dropwave_cost as cost

ARGS = ["--same-public-terms", "--cart-ms", "10", "--valid-ms", "1000"]
HEADER = b"burst,at_ms,until_ms\n"
RAW = (
    HEADER + b"1,0,35\n1,1,35\n1,10,35\n1,17,35\n1,25,35\n1,35,35\n2,0,200\n2,110,200\n"
)
EXPECTED = {
    "cart_ms": 10,
    "valid_ms": 1000,
    "requests": 8,
    "windows": 2,
    "own": {"carts": 6, "late": 3, "ok": 5, "reuse_ms": 0},
    "merge": {"carts": 5, "late": 2, "ok": 6, "reuse_ms": 0},
    "keep100": {"carts": 3, "late": 1, "ok": 7, "reuse_ms": 100},
    "keep1000": {"carts": 2, "late": 1, "ok": 7, "reuse_ms": 1000},
}


def evaluate(raw, args=ARGS):
    return cost.main(args, io.BytesIO(raw))


def simulate(arrivals, until, duration, shared, validity):
    # Advance millisecond by millisecond. Settle work before accepting arrivals.
    queue = active = success = calls = 0
    finish = last = None
    for clock in range(until):
        if finish == clock:
            success += active
            active = 0
            last = clock
        if shared:
            arrivals_now = arrivals.count(clock)
            if active:
                active += arrivals_now
            elif last is not None and clock - last < validity:
                success += arrivals_now
            else:
                queue += arrivals_now
        else:
            queue += arrivals.count(clock)
        if not active and queue:
            active = queue if shared else 1
            queue -= active
            calls += 1
            finish = clock + duration
    return {
        "carts": calls,
        "ok": success,
        "late": len(arrivals) - success,
        "reuse_ms": validity,
    }


class DropWaveCost(unittest.TestCase):
    def test_sample_and_isolated_cli(self):
        self.assertEqual(evaluate(RAW), EXPECTED)
        self.assertEqual(evaluate(RAW.rstrip().replace(b"\n", b"\r\n")), EXPECTED)
        self.assertEqual(evaluate(RAW, ARGS[3:] + ARGS[:3]), EXPECTED)
        cmd = [sys.executable, "-I", "-B", "-S", str(Path(cost.__file__).resolve())]
        for args, raw, code, result in [
            (ARGS, RAW, 0, EXPECTED),
            (ARGS, RAW + b"customer-EXAMPLE,0,1\n", 2, {"state": "hold"}),
            (ARGS[1:], RAW, 2, {"state": "hold"}),
            (ARGS + ["private-EXAMPLE"], RAW, 2, {"state": "hold"}),
        ]:
            with self.subTest(code=code, args=args):
                p = subprocess.run(
                    cmd + args, input=raw, capture_output=True, timeout=5, check=False
                )
                self.assertEqual((p.returncode, p.stderr), (code, b""))
                self.assertEqual(json.loads(p.stdout), result)

    def test_refuse_without_reading(self):
        for args in [
            [],
            ARGS[1:],
            ARGS + ARGS[:1],
            ARGS[:2] + ["0"] + ARGS[3:],
            ARGS[:-1] + ["1001"],
            ARGS[:-1] + ["09"],
            ARGS[:-1] + ["1e2"],
            ARGS[:3] + ARGS[1:3],
        ]:
            with self.assertRaises(ValueError):
                cost.main(args, None)

    def test_invalid(self):
        for raw in [
            b"",
            HEADER,
            b"\xef\xbb\xbf" + RAW,
            RAW + b"\n",
            RAW + b"\xff",
            RAW + b"1,1,1",
            HEADER + b"1,1,0",
            HEADER + b"0,1,20",
            HEADER + b"2,1,20",
            HEADER + b"1,1,20\n3,0,20",
            HEADER + b"1,3,20\n1,2,20",
            HEADER + b"1,1,20\n1,2,21",
            HEADER + b"1,1,20,4",
            HEADER + b'1,"1",20',
            HEADER + b"1,-1,20",
            HEADER + b"1,1,86400001",
            HEADER + b"1,86400001,20",
            HEADER + b"1,1,03",
            HEADER + b"1,1,20\r",
            HEADER + b"1, 0,20",
            HEADER + b"1,0,20\n" * 10001,
            RAW + b"9" * cost.LIMIT,
        ]:
            with self.subTest(raw=raw[:64]), self.assertRaises(ValueError):
                evaluate(raw)
        self.assertEqual(
            evaluate(HEADER + b"1,0,86400000\n" * 10000)["merge"]["carts"], 1
        )

    def test_validity_not_refreshed_on_hit_and_no_cross_burst(self):
        raw = HEADER + b"1,0,120\n1,11,120\n1,13,120\n2,13,120"
        x = evaluate(raw, ARGS[:-1] + ["3"])
        self.assertEqual(x["keep1000"], {"ok": 4, "late": 0, "carts": 3, "reuse_ms": 3})
        self.assertEqual(x["keep1000"], x["keep100"])
        x = evaluate(raw, ARGS[:-1] + ["0"])
        self.assertEqual(x["keep1000"], x["merge"])
        self.assertEqual(x["keep100"], x["merge"])

    def test_exhaustive_tiny_schedules(self):
        for arrivals in itertools.combinations_with_replacement(range(7), 4):
            for duration, valid in itertools.product((1, 2, 4), (0, 1, 3)):
                args = [*ARGS[:2], str(duration), ARGS[3], str(valid)]
                raw = HEADER + b"".join(f"1,{a},5\n".encode() for a in arrivals)
                out = evaluate(raw, args)
                for method, shared, age in [
                    ("own", False, 0),
                    ("merge", True, 0),
                    ("keep100", True, valid),
                    ("keep1000", True, valid),
                ]:
                    self.assertEqual(
                        out[method], simulate(arrivals, 5, duration, shared, age)
                    )


if __name__ == "__main__":
    unittest.main()
