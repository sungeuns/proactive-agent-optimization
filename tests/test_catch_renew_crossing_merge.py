"""Offline evidence and lifecycle tests for the isolated burst study."""

import asyncio
import unittest

from optional import catch_renew_crossing_merge as burst
from optional.catch_renew_crossing_merge_live import Flights


class BurstTests(unittest.TestCase):
    def test_replay(self):
        rows = burst.verified()
        self.assertEqual(len(rows), 18)
        self.assertEqual(sum(r["http"] for r in rows), 484)
        self.assertEqual(sum(r["callbacks"] for r in rows), 1452)
        for r in rows:
            mix = r["name"] == "mixed"
            n = {"same": 1, "mixed": 16, "split": 8}[r["name"]]
            self.assertEqual(r["http"], 64 if r["arm"] == "direct" else n)
            self.assertEqual(
                r["joined_before_work"], 64 - n if r["arm"] == "inflight" else 0
            )
            self.assertEqual(r["answers"], 64)
            self.assertEqual(r["accepted"], 48 if mix else 64)
            self.assertEqual(r["eligible"], 28 if mix else 64)
            self.assertEqual((r["held"], r["out"]), (8, 8) if mix else (0, 0))
            self.assertLessEqual(r["median_ms"], r["p95_ms"])
            self.assertLessEqual(r["p95_ms"], r["max_ms"])
            self.assertLessEqual(r["max_ms"], r["wall_ms"])

    def test_active_socket(self):
        rows = burst.verified(active=True)
        self.assertEqual([r["http"] for r in rows], [64, 1, 1, 64])
        for r in rows:
            self.assertEqual(
                (r["answers"], r["eligible"], r["arrived_during_request"]), (64, 64, 63)
            )
            self.assertEqual(r["joined_before_work"], 0)
        for field in ("sent", "read"):
            d = burst.read(True)
            r = d["runs"][1]
            r[field] = r["agents"][1][0]
            with self.assertRaises(ValueError):
                burst.audit(d, True)

    def test_corrupt_record(self):
        for mutate in (
            lambda d: d["after"]["rates"].__setitem__("04524", 4001),
            lambda d: d["runs"][4]["work"][0].__setitem__("zone", "63122"),
            lambda d: d["runs"][4]["agents"][8].__setitem__(2, 0),
            lambda d: d["runs"][4]["agents"][2][3].__setitem__("error", burst.lab.OUT),
            lambda d: d["runs"][7]["agents"][8].__setitem__(2, 0),
            lambda d: d["runs"][1]["agents"][63].__setitem__(1, 1),
            lambda d: d["runs"][1]["work"][0]["row"]["trace"][0].__setitem__(0, "GET"),
            lambda d: d["metrics"].pop(),
            lambda d: d["runs"].reverse(),
        ):
            doc = burst.read()
            mutate(doc)
            with self.assertRaises(ValueError):
                burst.audit(doc)


class FlightLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_completed_reuse(self):
        table = Flights()
        key = ("local", 3, "04524", "OW-A", 1, "KRW", "public-guest")

        def start(_):
            return asyncio.get_running_loop().create_future()

        first = table.join(key, start)
        self.assertIs(first, table.join(key, start))
        for i in range(len(key)):
            changed = table.join((*key[:i], "different", *key[i + 1 :]), start)
            self.assertIsNot(first, changed)
            changed.cancel()
        watcher = asyncio.shield(first)
        watcher.cancel()
        self.assertFalse(first.cancelled())
        first.set_result("done")
        # The callback to retire the original has not run yet.
        second = table.join(key, start)
        self.assertIsNot(first, second)
        await asyncio.sleep(0)
        self.assertIs(table.pending[key], second)
        second.set_exception(ValueError("failed"))
        with self.assertRaises(ValueError):
            await second
        await asyncio.sleep(0)
        self.assertFalse(table.pending)


if __name__ == "__main__":
    unittest.main()
