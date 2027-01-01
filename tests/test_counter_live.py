"""Guest sampling authority, real screen timing, and native page placement."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from optional import counter_article, counter_check, counter_live, counter_shift
from tests.test_unsignalled_live import Guest
from tools import counter, counter_kit


class Trial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve() / "seller"
        self.stamp = 1800000000000
        self.p = counter_live.seller("fast", self.stamp)
        self.enterContext(patch.object(counter, "now", lambda: self.stamp))
        self.guest = Guest()

    def tick(self):
        return counter.sample(self.folder, lambda _: self.guest)

    def test_sampler_has_no_personal_cap_and_retains_no_token(self):
        counter.begin(self.folder, self.p)
        first = self.tick()
        self.assertEqual(
            first, {"result": "sampled", "spent": 1, "expires": self.stamp + 16000}
        )
        stored = (self.folder / "watch.json").read_text()
        self.assertNotIn("synthetic", stored)
        self.assertNotIn("100000", stored)
        self.assertEqual(len(self.guest.calls), 3)
        self.assertEqual(self.guest.calls[2][2], {"id": 11, "quantity": 1})
        self.assertEqual(self.guest.calls[1][2]["billing_address"]["postcode"], "04524")
        self.assertEqual(self.tick(), {"result": "wait"})
        self.stamp += 8000
        self.guest.amount = 2500
        self.assertEqual(self.tick()["spent"], 2)
        self.assertEqual(
            counter.current(self.folder)["quote"]["values"], [97500, 2500, 0, 100000]
        )
        counter.stop(self.folder)
        self.assertEqual(counter.state.current(self.folder), {"stopped": True})
        with self.assertRaises(ValueError):
            self.tick()

    def test_no_budget_increase_after_failure(self):
        counter.begin(self.folder, self.p | {"budget": 2})
        self.tick()
        self.stamp += 8000
        self.guest.available = False
        with self.assertRaises(OSError):
            self.tick()
        self.assertIsNone(counter.current(self.folder)["quote"])
        self.stamp += 8000
        self.assertEqual(self.tick(), {"result": "done"})
        self.assertEqual(len(self.guest.calls), 4)

    def test_stop_during_first_network_call(self):
        counter.begin(self.folder, self.p)
        self.guest.abort = lambda: counter.stop(self.folder)
        with self.assertRaises(ValueError):
            self.tick()
        self.assertEqual(len(self.guest.calls), 1)
        self.assertEqual(counter.state.current(self.folder), {"stopped": True})

    def test_one_writer(self):
        counter.begin(self.folder, self.p)
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.tick()["result"], range(4)))
        self.assertCountEqual(results, ["sampled", "wait", "wait", "wait"])
        self.assertEqual(len(self.guest.calls), 3)

    def test_deadline_and_stale_work(self):
        counter.begin(self.folder, self.p | {"until": self.stamp // 1000 + 2})

        def late():
            self.stamp += 2000

        self.guest.abort = late
        with self.assertRaises(ValueError):
            self.tick()
        self.assertIsNone(counter.current(self.folder)["quote"])
        self.assertEqual(len(self.guest.calls), 1)
        with self.assertRaises(ValueError):
            self.tick()

    def test_scope(self):
        for bad in (
            {"origin": "http://bad.example"},
            {"product": [11, "a<script>"]},
            {"product": [11, "LEAD-B", 5]},
            {"budget": False},
            {"interval": 0},
            {"interval": 4},
            {"budget": 101},
            {"ttl": 1},
            {"ttl": 91},
            {"postal": "00000"},
            {"until": self.stamp // 1000 + 86401},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                counter.begin(self.folder, self.p | bad)
            self.assertFalse(self.folder.exists())

    def test_kit_standalone_and_consent(self):
        blob = counter_kit.package()
        kit = self.folder.parent / "Counter.zip"
        kit.write_bytes(blob)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            self.assertEqual(
                z.read("offerwatch-counter/offerwatch-counter.php"),
                (counter_kit.ROOT / counter_kit.PLUGIN).read_bytes(),
            )
            self.assertIsNone(z.testzip())
        cmd = [sys.executable, "-I", "-B", kit]
        self.assertEqual(
            json.loads(subprocess.check_output([*cmd, "demo"]))["totals"],
            [102200, 100000] * 2,
        )
        for flag in ([], ["--guest"]):
            result = subprocess.run(
                [*cmd, "start", self.folder, *flag],
                input=b"{}",
                capture_output=True,
                check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertFalse(self.folder.exists())


class Evidence(unittest.TestCase):
    def test_independent_clocks_and_transient_frame(self):
        data = json.loads(counter_live.OUT.read_bytes())
        scores = counter_check.verify(data)
        rows = scores["agents"]
        self.assertEqual(
            [v["hits"] for v in rows.values()], [0, 1, 0, 2, 1, 2, 0, 2, 0, 2, 2, 2]
        )
        self.assertEqual(rows["fast-7"]["unknown_frames"], [0, 1])
        self.assertEqual(rows["fast-7"]["display"][1], "?")
        self.assertEqual(rows["change-7"]["requests"], 25)
        self.assertEqual(rows["ample-7"]["requests"], 52)
        self.assertEqual(scores["seller"]["change"]["requests"], 15)

    def test_short_sales_and_customer_timing(self):
        data = json.loads(counter_live.SHORT_OUT.read_bytes())
        scores = counter_check.verify(data, short=True)
        self.assertEqual(
            [s["hits"] for s in scores["agents"].values()], [0, 2, 0, 2, 1, 2] + [0] * 6
        )
        self.assertEqual(scores["seller"]["fast"]["carts"], 16)
        self.assertEqual(scores["agents"]["change-7"]["carts"], 4)
        self.assertEqual(scores["agents"]["ample-7"]["carts"], 12)
        data["counter"] = counter_check.FIRST
        with self.assertRaises(ValueError):
            counter_check.verify(data, short=True)

    def test_reject_changed_measurement(self):
        data = json.loads(counter_live.OUT.read_bytes())
        for path, value in [
            (["counter"], "x"),
            (["screens", 3, "states", 1, 1], "wrong"),
            (["jobs", "fast", 0, "quote", "expires"], 9999999999999),
            (["pages", "0", "jobs", "change", "block"], "stale"),
            (["lanes", "change-7", "ticks", 0, "reply", "values", 3], 100000),
            (["changes", 1, "actual", "total"], 101000),
        ]:
            bad = deepcopy(data)
            cursor = bad
            for p in path[:-1]:
                cursor = cursor[p]
            cursor[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                counter_check.verify(bad)

    def test_placement_on_actual_description_template(self):
        data = json.loads(counter_article.OUTPUT.read_bytes())
        results = counter_article.score(data["capture"])
        self.assertEqual(results, data["summary"])
        self.assertEqual(
            [s["complete"] for s in results.values()], [12, 0, 12, 12, 0, 12]
        )
        for row in data["capture"]["renders"]:
            first, cart, description = row["offsets"]
            if row["front"] and row["count"]:
                self.assertTrue(cart < first < description)
            if not row["front"]:
                self.assertTrue(0 < first < cart)

    def test_offsets(self):
        archive = json.loads(counter_shift.OUT.read_bytes())
        self.assertEqual(counter_shift.experiment(), archive)
        self.assertEqual(len(archive["rows"]), 180)
        for _, period, _, mode, a, b, both, carts, visits in archive["rows"]:
            self.assertLessEqual(both, min(a, b))
            self.assertLessEqual(max(a, b), period)
            self.assertLessEqual(
                carts, min(visits, period * (18 if mode == "ample" else 4))
            )
            if mode == "native":
                self.assertEqual(a + b, 0)
