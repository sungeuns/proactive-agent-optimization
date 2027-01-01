import json
import subprocess
import sys
import tempfile
import unittest
from itertools import product
from pathlib import Path

from tools import offerwatch_renew_pool as reader

WATCH = {"id": "w1", "sku": "RP-01", "cap": 10000, "since": 10, "end": 80}
SECOND = WATCH | {"id": "w2", "cap": 9000}


def table(rev, price=12500, **overrides):
    row = {"sku": "RP-01", "price": price, "until": 90, "available": True}
    return {"shop": "demo", "revision": rev, "products": [row | overrides]}


class PricePoolReader(unittest.TestCase):
    def setUp(self):
        self.high, hits = reader.consume(table(1), [WATCH], {}, 10)
        self.assertEqual(hits, [])

    def test_split_private_thresholds_reorder_and_repeat(self):
        watches = [WATCH, SECOND, WATCH | {"id": "w3", "sku": "RP-02"}]
        state = {}
        for rev, price, expected in (
            (1, 12000, []),
            (2, 10000, ["w1"]),
            (3, 9400, []),
            (4, 9000, ["w2"]),
            (5, 11000, []),
            (6, 8000, ["w1", "w2"]),
        ):
            public = table(rev, price)
            public["products"].extend(table(rev, 8000, sku="RP-02")["products"])
            now = 20 + rev
            state, hits = reader.consume(public, watches, state, now)
            self.assertEqual(hits, expected)
            public["products"].reverse()
            before = json.loads(json.dumps(state))
            self.assertEqual(
                reader.consume(public, watches[::-1], state, now), (before, [])
            )
            self.assertEqual(state, before)

    def test_observed_before_registration_is_not_enough(self):
        early, _ = reader.consume(table(1), [WATCH], {}, 9)
        for state in ({}, early):
            self.assertEqual(reader.consume(table(3, 8000), [WATCH], state, 11)[1], [])
        low, _ = reader.consume(table(1, 8500), [WATCH], {}, 10)
        self.assertEqual(reader.consume(table(3, 8000), [WATCH], low, 11)[1], [])
        # Gaps skip unknown prices. The two observed prices can still cross.
        self.assertEqual(
            reader.consume(table(3, 8000), [WATCH], self.high, 11)[1], ["w1"]
        )

    def test_consent_or_product_change_disarms(self):
        for replacement in (
            [],
            [WATCH | {"id": "w2"}],
            [WATCH | {"cap": 9500}],
            [WATCH | {"since": 11}],
            [WATCH | {"end": 70}],
            [WATCH | {"sku": "RP-02"}],
        ):
            with self.subTest(replacement=replacement):
                intermediate, hits = reader.consume(
                    table(2, 9000), replacement, self.high, 11
                )
                self.assertEqual(hits, [])
                self.assertEqual(
                    reader.consume(table(3, 9000), [WATCH], intermediate, 12)[1], []
                )
        # A revocation also applies when the table hasn't changed.
        revoked, _ = reader.consume(table(1), [], self.high, 11)
        missing, _ = reader.consume(table(2) | {"products": []}, [WATCH], self.high, 11)
        for state in (revoked, missing):
            self.assertEqual(reader.consume(table(3, 9000), [WATCH], state, 12)[1], [])
            new, _ = reader.consume(table(4), [WATCH], state, 13)
            self.assertEqual(
                reader.consume(table(5, 9000), [WATCH], new, 14)[1], ["w1"]
            )

    def test_full_boundary_grid(self):
        for price, stock, until, now in product(
            [9999, 10000, 10001], [True, False], [0, 78, 79, 80, 81], [78, 79, 80]
        ):
            with self.subTest(price=price, stock=stock, until=until, now=now):
                page = table(2, price, available=stock, until=until)
                state, hits = reader.consume(page, [WATCH], self.high, now)
                eligible = stock and price <= 10000 and now < min(until, 80)
                self.assertEqual(hits, ["w1"] if eligible else [])
                if price <= 10000:
                    # An expired or unavailable low consumes that crossing as well.
                    self.assertEqual(
                        reader.consume(table(3, 9000), [WATCH], state, now)[1], []
                    )

    def test_wrong_store_replay_conflict_and_clock_rollback(self):
        state, _ = reader.consume(table(2), [WATCH], self.high, 20)
        for public, now in (
            (table(3, 9000) | {"shop": "another"}, 21),
            (table(1, 9000), 21),
            (table(2, 9000), 21),
            (table(3, 9000), 19),
        ):
            with self.assertRaises(ValueError):
                reader.consume(public, [WATCH], state, now)

    def test_invalid_data_fails_closed(self):
        invalid = [
            (table(0), [WATCH]),
            (table(1.0), [WATCH]),
            (table(2, True), [WATCH]),
            (table(2, 0), [WATCH]),
            (table(2, 1.2), [WATCH]),
            (table(2, 2**63), [WATCH]),
            (table(2, until=-1), [WATCH]),
            (table(2, available=1), [WATCH]),
            (table(2, extra=3), [WATCH]),
            (table(2) | {"products": table(2)["products"] * 2}, [WATCH]),
            (table(2), [WATCH, WATCH]),
            (table(2), [WATCH | {"end": 10}]),
            (table(2), [WATCH | {"id": "w\n1"}]),
            (table(2), [WATCH | {"cap": "9000"}]),
        ]
        for public, watches in invalid:
            with (
                self.subTest(public=public, watches=watches),
                self.assertRaises(ValueError),
            ):
                reader.consume(public, watches, self.high, 11)
        for corrupt in ([], {"at": 10}, self.high | {"above": ["bad"]}):
            with self.assertRaises(ValueError):
                reader.consume(table(2), [WATCH], corrupt, 11)


class PricePoolCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.public = self.base / "public.json"
        self.watches = self.base / "watches.json"
        self.state = self.base / "state.json"
        self.watches.write_text(json.dumps([WATCH, SECOND]), encoding="utf-8")

    def invoke(self, *args):
        return subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-S",
                str(Path(reader.__file__).resolve()),
                *args,
            ],
            cwd=self.base,
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )

    def apply(self, public, now=10, success=True):
        self.public.write_text(
            public if isinstance(public, str) else json.dumps(public), encoding="utf-8"
        )
        result = self.invoke(
            "apply", self.public, self.watches, self.state, "--now-ms", str(now)
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)["hits"]
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn("w1", result.stderr)

    def test_demo_and_separate_process_replay(self):
        demo = self.invoke()
        self.assertEqual(demo.returncode, 0, demo.stderr)
        self.assertEqual(
            [json.loads(line)["hits"] for line in demo.stdout.splitlines()],
            [[], ["w1"], []],
        )
        self.assertEqual(self.apply(table(1)), [])
        saved = self.state.read_text(encoding="utf-8")
        for private in ('"w1"', '"w2"', "RP-01", '"cap"'):
            self.assertNotIn(private, saved)
        self.assertEqual(self.apply(table(2, 9500), 11), ["w1"])
        self.assertEqual(self.apply(table(2, 9500), 12), [])
        self.assertEqual(self.apply(table(3, 9000), 13), ["w2"])

    def test_failures_never_clobber_previous_state(self):
        self.apply(table(1))
        saved = self.state.read_bytes()
        self.apply(table(1, 9000), success=False)
        self.apply(
            json.dumps(table(2)).replace('{"shop"', '{"shop":"other","shop"'),
            success=False,
        )
        locked = self.base / "state.json.lock"
        locked.touch()
        self.apply(table(2, 9000), 11, success=False)
        self.assertTrue(locked.exists())
        self.assertEqual(saved, self.state.read_bytes())
        locked.unlink()
        self.state.write_bytes(b"{}")
        self.apply(table(2, 9000), 11, success=False)
        self.assertEqual(self.state.read_bytes(), b"{}")
