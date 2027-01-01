"""Independent accounting and integration checks over the frozen price experiments."""

import gzip
import hashlib
import json
import subprocess
import sys
import unittest
import zlib
from pathlib import Path

from optional import price_refresh as bench
from optional.store_prices import MANIFEST, validate_files
from tools.woo_delta import make, packed, restore
from tools.woo_list import encode, review

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/refresh"


class Transfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(bench.REPORT.read_bytes())

    def test_recompute_all_synthetic_controls(self):
        matching_zlib = self.data["zlib"] == zlib.ZLIB_RUNTIME_VERSION
        for count in bench.COUNTS:
            old = bench.synthetic(count)
            cases = self.data["panels"][str(count)]["cases"]
            self.assertEqual(set(cases), set(bench.CASES))
            for name, expected in cases.items():
                directions = bench.scenario(count, name)
                doc = bench.updated(old, directions)
                cell = bench.evaluate(old, doc, with_dict=False)
                self.assertEqual(cell["candidates"], directions.count(-1))
                self.assertEqual(cell["missing"], directions.count(None))
                self.assertEqual(
                    cell["changes"], directions.count(-1) + directions.count(1)
                )
                self.assertEqual(cell["mode"], expected["mode"])
                for mode, run in cell["costs"].items():
                    frozen = expected["costs"][mode]
                    self.assertGreater(run["total"], run["body"])
                    self.assertEqual(run["requests"], frozen["requests"])
                    if matching_zlib:
                        self.assertEqual(run, frozen)
                    if mode.startswith("pages"):
                        self.assertEqual(run["requests"], count // int(mode[5:]))
                    if mode.startswith("directory") and name == "cluster":
                        self.assertEqual(run["requests"], 2)
            unchanged = cases["unchanged"]["costs"]
            self.assertEqual(unchanged["conditional"]["body"], 0)
            self.assertLess(
                unchanged["conditional"]["total"], unchanged["delta"]["total"]
            )
            self.assertLess(
                cases["withdraw"]["costs"]["delta"]["total"],
                cases["withdraw"]["costs"]["reset_on_missing"]["total"],
            )
        self.assertEqual(self.data["panels"]["10000"]["cases"]["all"]["mode"], "values")

    def test_archive_denominators_and_controls(self):
        raw = MANIFEST.read_bytes()
        validate_files(json.loads(raw))
        source = self.data["archive"]
        self.assertEqual(source["manifest_sha256"], hashlib.sha256(raw).hexdigest())
        pairs = source["pairs"]
        self.assertEqual([p["scan"] for p in pairs], [i for i in range(27) if i % 9])
        for p in pairs:
            self.assertGreaterEqual(p["before"], 10000)
            self.assertEqual(p["changes"], p["up"] + p["down"])
            self.assertEqual(p["candidates"], p["down"])
            self.assertEqual(p["changes"] + p["unchanged"] + p["missing"], 10000)
            costs = p["costs"]
            if p["missing"]:
                self.assertEqual(
                    costs["reset_on_missing"]["body"], costs["full"]["body"]
                )
            else:
                self.assertEqual(costs["reset_on_missing"], costs["delta"])
        self.assertEqual(sum(r["missing"] for r in pairs), 17)
        self.assertEqual(sum(r["down"] for r in pairs), 17852)
        totals = {
            k: sum(p["costs"][k]["total"] for p in pairs) for k in pairs[0]["costs"]
        }
        self.assertGreater(totals["conditional"], 10 * totals["delta"])
        self.assertLess(totals["conditional"], 100 * totals["delta"])
        self.assertEqual(
            sum(
                p["costs"]["conditional"]["total"] >= 100 * p["costs"]["delta"]["total"]
                for p in pairs
            ),
            7,
        )

    def test_chain_counts_cold_cost_and_loss(self):
        for session in self.data["sequences"]:
            n = session["products"]
            self.assertEqual(session["reads"], 360)
            self.assertEqual(session["rows_observed"], 360 * n)
            self.assertEqual(session["lost_at"], 120)
            self.assertEqual(session["seconds_between"], 5)
            self.assertEqual(
                [p["reads"] for p in session["prefixes"]], [2, 10, 60, 120, 360]
            )
            initial = self.data["panels"][str(n)]["initial"]
            for key, result in session["totals"].items():
                total = [x["including_initial"][key] for x in session["prefixes"]]
                self.assertEqual(result["requests"], 360)
                self.assertEqual(total, sorted(set(total)))
                self.assertGreater(total[0], initial[key]["total"])
                self.assertEqual(total[-1], result["total"])
                self.assertGreater(total[-1], result["body"])
            self.assertGreater(
                session["delta_with_one_loss"], session["totals"]["delta"]["total"]
            )
            self.assertLess(
                session["totals"]["dictionary"]["total"],
                session["totals"]["delta"]["total"],
            )
        trial = bench.series(100, rounds=10, with_dict=False)
        self.assertEqual(trial["totals"]["delta"]["requests"], 10)
        if self.data["zlib"] == zlib.ZLIB_RUNTIME_VERSION:
            self.assertEqual(
                self.data["sequences"][0]["prefixes"][1]["including_initial"]["delta"],
                trial["totals"]["delta"]["total"],
            )

    def test_cli_examples_bound_to_guest_store(self):
        trial = json.loads((ROOT / "results/woo-delta-cart.json").read_bytes())[
            "trials"
        ][0]
        a, b, c = [r["snapshot"] for r in trial["phases"][:3]]
        for name, doc in (
            ("initial", a),
            ("discount", b),
            ("change", make(a, b)),
            ("unchanged", make(b, c)),
        ):
            self.assertEqual(
                (EXAMPLE / (name + ".json")).read_text().strip(), encode(doc)
            )
        report = json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "tools.woo_delta",
                    "compare",
                    EXAMPLE / "initial.json",
                    EXAMPLE / "discount.json",
                ],
                cwd=ROOT,
            )
        )
        self.assertEqual(report["changed_existing_rows"], 1)
        self.assertEqual(report["update_gzip_bytes"], len(packed(make(a, b))))
        self.assertNotIn("UTC", str(report))
        self.assertEqual(make(b, c)["rows"], [])
        watches = json.loads((EXAMPLE / "watch.json").read_bytes())
        self.assertEqual(
            review(c, watches, "lab-kr", c["observed"], 30)["confirm_cart"], [109]
        )

    def test_all_saved_terms_frames_round_trip(self):
        runs = json.loads((ROOT / "results/woo-terms-signal.json").read_bytes())[
            "trials"
        ]
        for t in runs:
            last = None
            for sample in t["samples"]:
                doc = {
                    "format": "ow-lab/1",
                    "market": "lab-kr",
                    "currency": "KRW",
                    "observed": sample["observed"],
                    "until": sample["until"],
                    "items": t["catalogs"][sample["catalog"]],
                }
                change = make(last, doc) if last else doc
                if sample["step"] == 22:
                    self.assertTrue(sample["changed"])
                    self.assertEqual(change["rows"], [])
                last = restore(
                    last,
                    json.loads(gzip.decompress(packed(change))),
                    "lab-kr",
                    doc["observed"],
                    30,
                )
                self.assertEqual(last, doc)
                if sample["step"] == 22:
                    self.assertEqual(
                        sample["oracle"]["total"],
                        90000 if t["amount"] == 100000 else 104999,
                    )
        self.assertEqual(
            [
                sum(t["summary"][k]["post_enrollment_carts"] for t in runs)
                for k in ("always", "terms", "terms_periodic", "lost_periodic")
            ],
            [48, 4, 15, 14],
        )
