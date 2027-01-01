"""A counterexample to deciding held quantities from identical public observations."""

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_shelfbell as experiment
from optional import catch_renew_shelfbell_audit as audit
from optional import catch_renew_shelfbell_kit as kit
from tools import offerwatch_renew_shelfbell_compare as hints


class PublicInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = experiment.load("first")

    def test_unchanged_form_and_api_but_opposite_carts(self):
        low = {
            r["store"]["free"]: r
            for r in self.doc["rows"]
            if r["store"]["unit"] == 96000
        }
        self.assertEqual(set(low), set(range(4)))
        self.assertEqual(*(experiment.signature(low[n]["store"]) for n in (0, 3)))
        for n in range(4):
            row = low[n]
            # Re-evaluate just the anonymous fields against both independent carts.
            source = {k: row["store"][k] for k in ("api", "html", "seller")}
            outcomes = experiment.capture.hints(source)
            self.assertEqual(
                [v[-1] for v in outcomes.values()], [2, (2, 1, 2, 2)[n], min(n, 2)]
            )
            for j in (1, 2):
                signals = hints.compare("OW-Q", j, *experiment.capture.inputs(source))
                self.assertEqual(
                    signals["seller"]["state"] == "possible",
                    row["baskets"][j - 1]["status"] == 201,
                )
                self.assertEqual(
                    signals["verdict"], "conflict" if n < j else "possible"
                )

    def test_identification_bound(self):
        for mode in experiment.PINS:
            doc = experiment.load(mode)
            self.assertTrue(experiment.collision(doc))
            result = audit.ambiguity(doc)
            self.assertEqual(
                (result["ticks"], result["exposed"], result["errorsAtBest"]),
                (28, 16, 7),
            )
            self.assertEqual(
                experiment.policy([doc], "api")["false"], result["errorsAtBest"]
            )
            self.assertEqual(
                experiment.policy([doc], "change"),
                {"ticks": 28, "checks": 24, "missed": 2, "false": 2},
            )
            self.assertEqual(
                experiment.policy([doc], "ifThree"),
                {"ticks": 28, "checks": 16, "missed": 0, "false": 0},
            )

    def test_captured_sources_and_fresh_replay(self):
        for mode in experiment.PINS:
            doc = experiment.load(mode)
            for r in doc["rows"]:
                values = experiment.capture.hints(r["store"])
                values[2] = experiment.capture.fresh(r["baskets"])
                self.assertEqual(
                    {p["i"]: tuple(p["body"]) for p in r["packets"]}, values
                )
            self.assertEqual(
                doc["sources"]["optional/catch_renew_shelfbell_capture.py"],
                experiment.old.lab.digest(
                    experiment.OUT.with_name(
                        "catch-renew-shelfbell-capture.py.txt"
                    ).read_bytes()
                ),
            )

    def test_evidence_disagreement_stops_validation(self):
        for mutate in (
            lambda d: d["sources"].pop("optional/catch_renew_shelfbell_store.py"),
            lambda d: d["rows"][1]["packets"][0]["body"].__setitem__(3, 0),
            lambda d: d["rows"][0]["baskets"][1].__setitem__("status", 400),
            lambda d: d["rows"][0]["store"]["seller"].__setitem__("left", 1),
            lambda d: d["trial"]["stream"]["reviews"][0].__setitem__("qty", 1),
        ):
            doc = deepcopy(self.doc)
            mutate(doc)
            with self.assertRaises(
                (AssertionError, ValueError, RuntimeError, KeyError)
            ):
                experiment.inspect(doc)

    def test_screen_and_sensitivity(self):
        data = audit.calculate()
        self.assertEqual(data["async"]["thresholds"]["500"], [10, 16, 18, 22])
        self.assertEqual(data["sync"]["thresholds"]["500"], [6, 12, 18, 18])
        for section in data.values():
            exposure = section["exposure"]
            self.assertEqual(exposure["intervals"], 100)
            for lane in exposure["lanes"]:
                self.assertTrue(
                    0 < lane["innerUs"] <= lane["outerUs"] < exposure["lengthUs"]
                )
            scores = section["thresholds"]
            for i in range(4):
                sequence = [scores[k][i] for k in sorted(scores, key=int)]
                self.assertEqual(sequence, sorted(sequence, reverse=True))
        self.assertEqual(json.loads(audit.OUT.read_bytes()), data)
        html, api, cart, seller = data["async"]["exposure"]["lanes"]
        self.assertEqual(
            [x["exact"] for x in (html, api, cart, seller)], [2829, 1528, 827, 287]
        )
        self.assertLess(html["exact"], 10 * seller["exact"])
        self.assertGreater(html["innerUs"], 10 * seller["innerUs"])
        self.assertLess(html["innerUs"], 10 * seller["outerUs"])

    def test_archived_bundle(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            self.assertIsNone(z.testzip())
            rows = json.loads(z.read("observations.json"))
            self.assertEqual(rows, kit.observed(self.doc))
            for filename, field in (
                ("sample.html", "html"),
                ("api.json", "api"),
                ("seller.json", "seller"),
            ):
                self.assertEqual(z.read(filename).decode(), rows[1][field])
            self.assertEqual(
                hints.compare("OW-Q", 2, rows[1]["html"], rows[1]["api"])["verdict"],
                "possible",
            )
            self.assertEqual(rows[1]["cart"], [None, None])

    @unittest.skipUnless(
        shutil.which("node") and sys.platform.startswith("linux"), "Linux and Node.js"
    )
    def test_seller_alone_publishes_while_invalid_signal_is_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for file, content in kit.engine().items():
                (home / file).write_bytes(content)
            samples = home / "observations.json"
            records = [
                {"seller": r["seller"]} for r in json.loads(samples.read_bytes())
            ]
            args = [sys.executable, "-I", "-B", "-S", "pipe_demo.py"]
            samples.write_text(json.dumps(records))
            output = subprocess.run(
                args, cwd=home, check=True, capture_output=True, timeout=30
            )
            lines = [json.loads(v) for v in output.stdout.splitlines()]
            self.assertEqual(
                [r["action"] for r in lines[:-1]],
                ["hold"] * 3 + ["display", "withdraw"],
            )
            self.assertEqual(lines[3]["total"], 196000)
            self.assertEqual(
                lines[-1],
                {
                    "frames": 5,
                    "reviews": 1,
                    "displays": 1,
                    "withdrawals": 1,
                    "mcpReads": 3,
                    "visible": 0,
                    "external": 0,
                },
            )
            records[3]["seller"] = json.dumps(
                {"sku": "OW-Q", "kind": "unknown", "left": None, "unit": None}
            )
            samples.write_text(json.dumps(records))
            fail = subprocess.run(
                args, cwd=home, capture_output=True, timeout=15, check=False
            )
            self.assertNotEqual(fail.returncode, 0)
            self.assertFalse(fail.stdout)
