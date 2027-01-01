import base64
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_pricecast as trial
from optional import catch_renew_pricecast_kit as kit
from optional import catch_renew_pricecast_recovery as recovery
from optional import catch_renew_pricecast_workers as shop


class Trials(unittest.TestCase):
    def test_all_measurements(self):
        result = trial.compute()
        self.assertEqual(json.loads(trial.OUT.read_bytes()), result)
        for case, arms in result["groups"].items():
            self.assertEqual(len(arms), 6)
            for name, m in arms.items():
                self.assertEqual(m["http"], m["up"] + m["down"])
                self.assertEqual(
                    m["requests"], 64 if name == "poll" else 8 if case == "reset" else 2
                )
                self.assertEqual(m["amounts"], 4096)
                self.assertEqual(m["opportunities"], 52 if case == "dense" else 32)
                self.assertEqual(m["hits"] + m["missingBase"], m["opportunities"])
                self.assertEqual(m["late"] + m["false"], 0)
            self.assertEqual(min(arms, key=lambda k: arms[k]["http"]), "zipcompact")

    def test_early_and_corrupt_response(self):
        for change in ["early", "state", "packet", "unsent"]:
            row = trial.load("first")[0]
            packet = row["answers"]["compact"][0]
            if change == "early":
                packet[-1][1][0] = row["start"]
            if change == "state":
                packet[-1][1][1] = "unexpected"
            if change == "packet":
                packet[2] = base64.b64encode(base64.b64decode(packet[2])[:-1]).decode()
            if change == "unsent":
                row["sent"]["compact"][5] = row["start"]
            with self.assertRaises(ValueError):
                trial.audit(row, trial.p.read(), "sparse", False)

    def test_one_time_resume(self):
        result = recovery.compute()
        self.assertEqual(result, json.loads(recovery.OUT.read_bytes()))
        c = result["replay"]
        self.assertEqual(c["continuityRight"], c["chances"])
        self.assertEqual(c["clearRight"] + c["restarts"], c["chances"])
        self.assertEqual(c["continuityFalse"], 0)
        self.assertGreater(c["priceOnlyFalse"], 300)
        self.assertEqual(result["controls"]["cases"], 275)
        self.assertEqual(result["controls"]["candidates"], 4)
        self.assertEqual(result["controls"]["usedAgain"], 0)

    def test_shop(self):
        result = shop.compute()
        self.assertEqual(result, json.loads(shop.OUT.read_bytes()))
        self.assertEqual(result["reference"]["cart"]["cartCalls"], 256)
        for n, arms in result["groups"].items():
            for name, record in arms.items():
                independent = name == "alone"
                self.assertEqual(
                    record["peaks"], [[int(n) if independent else 1] * 2] * 2
                )
                c = record["cost"]["final"]
                self.assertEqual(c["requests"], 128 if independent else 2)
                self.assertEqual(c["badDisplay"] + c["wrong"], 0)
                self.assertEqual(c["right"], 8192)
                self.assertEqual(c["displayOpportunities"], 12)
                self.assertLessEqual(record["medianMs"], record["p95Ms"])
                if not independent:
                    self.assertEqual(c["within700"], 128)
                    self.assertEqual(c["timely"], 12)

    def test_shop_tamper(self):
        rows = shop.load("first")
        rows["trials"][0]["waves"][0]["events"][0]["lane"] = 1
        with self.assertRaises(ValueError):
            shop.audit(rows, False)

    def test_meter_bounds(self):
        q = {"lane": 0, "start": 10000, "end": 20000}
        m = [0, 0, 0, 0, 0, 0, 12, 17]
        self.assertEqual(shop.lanes([q], iter([m]), 1), ([m[:5]], 1))
        for inputs in [
            [m, m],
            [m[:6] + [7, 20]],
            [m[:6] + [10, 22]],
            [m[:6] + [16, 16]],
        ]:
            with self.assertRaises(ValueError):
                shop.lanes([q] * len(inputs), iter(inputs), 1)


class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.directory = Path(cls.temp.name)
        cls.raw = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(cls.raw)) as z:
            z.extractall(cls.directory)
        cls.data = (cls.directory / "example.csv").read_bytes()

    def test_embedded(self):
        with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
            self.assertIsNone(z.testzip())
            page = z.read("실습.html")
            self.assertEqual(page, (kit.ROOT / kit.PAGE).read_bytes())
            body = re.search(rb'const kit =\s*"([^"]+)"', page).group(1)
            with zipfile.ZipFile(
                io.BytesIO(base64.b64decode(body, validate=True))
            ) as inside:
                self.assertEqual(
                    set(z.namelist()) - {"실습.html"}, set(inside.namelist())
                )
                self.assertTrue(
                    all(inside.read(n) == z.read(n) for n in inside.namelist())
                )
                self.assertIn("resume.py", inside.namelist())
        for path in (kit.KIT, kit.ROOT / kit.KIT.name):
            if path.exists():
                self.assertEqual(path.read_bytes(), self.raw)

    def call(self, raw, *args, bad=False):
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "demo.py", *args],
            cwd=self.directory,
            input=raw,
            check=False,
            capture_output=True,
            timeout=6,
        )
        if bad:
            self.assertEqual(r.returncode, 2)
            self.assertNotIn(b"Traceback", r.stderr)
            self.assertEqual(r.stdout, b"")
            return None
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_compares_deadlines(self):
        doc = self.call(self.data)
        self.assertEqual(
            [doc[k] for k in ("editions", "items", "pollMissed", "polls")], [3, 4, 1, 2]
        )
        self.assertEqual(doc["smallestTimely"], "compact")
        self.assertLess(doc["estimatedBytes"]["poll"], doc["estimatedBytes"]["compact"])
        fast = self.call(self.data, "--poll", "1", "--deadline", "1")
        self.assertEqual([fast["pollMissed"], fast["polls"]], [0, 3])
        self.assertLess(
            fast["estimatedBytes"]["compact"], fast["estimatedBytes"]["poll"]
        )

    def test_idle_expense(self):
        data = self.data.replace(b"1800000001000", b"1800003600000").replace(
            b"1800000002000", b"1800007200000"
        )
        out = self.call(data, "--heartbeat", "30", "--schedule")
        self.assertEqual(out["smallestTimely"], "scheduled")
        self.assertEqual(out["idleSignals"], 239)
        self.assertEqual(self.call(data, "--poll", "3600")["smallestTimely"], "poll")

    def test_anonymous_input(self):
        for change in (
            b"",
            self.data.replace(b"seq,", b"user,seq,"),
            self.data.replace(b"OW-B", b"OW-A"),
            self.data.replace(b"OW-B", b"ow-a"),
            self.data.replace(b"2,180", b"4,180"),
            self.data.replace(b"OW-B", b"alice@example.org"),
            self.data.replace(b",1,0\n", b",1,2\n"),
            self.data.replace(b"OW-B", b"X", 1),
        ):
            self.call(change, bad=True)
        self.call(self.data, "--deadline", "0", bad=True)

    def test_publisher_usage(self):
        code = (
            (self.directory / "사용법.ko.md")
            .read_text()
            .split("<<'PY'\n")[1]
            .split("\nPY\n")[0]
        )
        r = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "-"],
            input=code.encode(),
            capture_output=True,
            timeout=6,
            cwd=self.directory,
            check=True,
        )
        self.assertEqual(r.stdout, b"(100000, None)\n")
