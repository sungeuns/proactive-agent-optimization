"""Regress the two native routes and two seller experiments without opening a desktop."""

import io
import json
import shutil
import struct
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.companion import host, notice, owner
from optional import closed_budget, closed_evidence, closed_page, closed_proof
from tools import companion, companion_kit

ROOT = closed_evidence.ROOT


class Host(unittest.TestCase):
    def test_invoking_origin_and_minimal_commands_only(self):
        with TemporaryDirectory() as td:
            d = Path(td)
            origin = "chrome-extension://" + "a" * 32 + "/"
            (d / "origin.txt").write_text(origin)
            shutil.copyfile(ROOT / "examples/companion/owner.py", d / "owner.py")

            def call(payload, caller=origin, extra=0):
                return host.respond(
                    caller,
                    d,
                    io.BytesIO(struct.pack("=I", len(payload) + extra) + payload),
                )

            arm = b'{"action":"arm"}'
            with self.assertRaises(ValueError):
                call(arm, origin[:-1])
            with self.assertRaises(ValueError):
                call(arm, extra=1)
            for body in [
                b"{}",
                b'{"action":"quote"}',
                b'{"action":"stop","action":"arm"}',
                b'{"action":"arm","sku":"different"}',
                b"x" * 65,
            ]:
                with self.assertRaises(ValueError):
                    call(body)
            self.assertFalse((d / "watch.db").exists())
            self.assertEqual(call(arm), {"ok": True, "status": "armed"})
            self.assertEqual(call(b'{"action":"stop"}')["status"], "stopped")
            self.assertFalse(call(arm)["ok"])
            self.assertEqual(call(b'{"action":"status"}')["status"], "stopped")

    def test_revision_mismatch_and_validation(self):
        with TemporaryDirectory() as td:
            calls = []

            def notify(ttl):
                calls.append(ttl)
                return 1

            for i, rev in enumerate((True, 1, 2)):
                o = owner.Owner(Path(td) / str(i))
                o.handle("arm")
                q = lambda rev=rev: {**owner._OFFER, "rev": rev}
                with self.assertRaises(ValueError):
                    o.tick(0, 1000, q, notify, lambda: 0, revision=True)
                x = o.tick(0, 1000, q, notify, lambda: 0, revision=2)
                self.assertEqual(x["status"], "sent" if rev == 2 else "declined")
            self.assertEqual(calls, [760])

    def test_source_information_and_format_controls(self):
        for minimum in (0, 89999, 90000, 90001, 99000, 100000, 100001, 150000):
            for fee in (0, 10000, 10001, 15000):
                for before in (False, True):
                    terms = {"minimum": minimum, "fee": fee, "before_coupon": before}
                    state = {
                        "price": 100000,
                        "stock": True,
                        "price_html": "<p>UTC</p>",
                        "terms": terms,
                    }
                    for alt in (False, True):
                        html = notice.emit("flex", state, alt)
                        enriched = notice.emit("json", state, alt)
                        self.assertEqual(enriched.split("<script")[0], html)
                        for mode, doc in (("flex", html), ("json", enriched)):
                            self.assertEqual(notice.parse(mode, doc), terms)
                            skip = (
                                100000 if before else 90000
                            ) < minimum and fee > 10000
                            self.assertEqual(
                                notice.choose(mode, 1, doc), "skip" if skip else "quote"
                            )
                        if alt:
                            self.assertEqual(notice.choose("terms", 1, html), "quote")
                        for invalid in (
                            enriched + enriched,
                            enriched + "?",
                            enriched.replace('"fee":', '"additional":'),
                            enriched.replace("쿠폰", "적립"),
                        ):
                            self.assertEqual(notice.choose("json", 1, invalid), "quote")
        with self.assertRaises(ValueError):
            companion.example(-1, 0)


def read(name):
    return json.loads((ROOT / f"results/closed{name}.json").read_bytes())


class Trials(unittest.TestCase):
    def test_paired_results_and_costs(self):
        data = closed_proof.collect()
        for d in data["clock"]:
            self.assertEqual(
                [
                    (r["hits"], r["eligible_checks"], r["unwanted"])
                    for r in d["summary"].values()
                ],
                [(2, 3, 0), (6, 8, 0)],
            )
            rows = {r["case"]: r["out"]["agent"] for r in d["events"]}
            self.assertTrue(rows["closed"]["hit"])
            self.assertTrue(rows["race"]["hit"])
            self.assertFalse(rows["blocked"]["spans"])
            self.assertIsNotNone(rows["blocked"]["accepted"])
            self.assertIn("outside", rows["timeout_only"]["flags"])
            self.assertFalse(rows["timeout_only"]["hit"])
            self.assertFalse(rows["stop"]["quote"])
            self.assertIsNotNone(rows["cancel"]["quote"])
            self.assertFalse(rows["cancel"]["spans"])
        for i, d in enumerate(data["signal"]):
            self.assertEqual(
                [r["hits"] for r in d["summary"].values()], [0, 1, 2, 2, 3, 3 - i]
            )
            self.assertEqual(
                [r["checks"] for r in d["summary"].values()], [0, 4, 3, 3, 3, 3]
            )
            self.assertEqual(
                sum(v["problems"] for v in d["summary"].values()), [2, 4][i]
            )
            self.assertFalse(
                any(
                    v["spans"]
                    for w in d["cases"][-1]["events"]
                    for v in w["out"].values()
                )
            )
        self.assertEqual(closed_page.page(), closed_page.PAGE.read_text())

    def test_two_fixed_checks_miss_late_start(self):
        for d in closed_budget.collect():
            self.assertEqual(
                [
                    (r["hit"], r["polls"], r["quotes"], r["messages"], r["issues"])
                    for r in d["summary"].values()
                ],
                [(1, 0, 1, 5, 0), (3, 4, 3, 5, 0), (4, 8, 4, 5, 0)],
            )
            for v in d["rows"]["delayed"].values():
                self.assertFalse(v["hit"])
            self.assertEqual(d["rows"]["first"]["twice"]["source"], "timer")

    def test_detects_ambiguous_screens(self):
        original = read("")["rows"][1]["frames"]["agent"]
        self.assertTrue(closed_evidence.score(original)["hit"])
        i = next(i for i, f in enumerate(original) if f[1] == "exact") + 2
        for image, n, q in (
            ("blank", 0, 0),
            ("unknown", 1, 0),
            ("wrong", 1, 0),
            ("exact", 1, 1),
        ):
            changed = original.copy()
            changed[i] = [changed[i][0], image, n, q]
            self.assertFalse(closed_evidence.score(changed)["hit"])
        self.assertFalse(
            closed_evidence.score(original[:i] + original[i + 15 :])["hit"]
        )

    def test_rejects_inconsistent_experiment(self):
        d = read("-signal")
        d["rows"][0]["windows"][0]["source"]["item"] = True
        with self.assertRaises(ValueError):
            closed_proof.signals(d, False)
        d = read("-recovery")
        d["rows"][0]["rows"]["event"]["checks"] = [{"scheduled": 5750}]
        with self.assertRaises(ValueError):
            closed_budget.analyse(d, False)
        d = read("")
        d["rows"][1]["timing"]["exit"]["agent"] = 3
        with self.assertRaises(ValueError):
            closed_evidence.analyse(d, False)

    def test_portable(self):
        blob = companion_kit.package()
        self.assertEqual(blob, companion_kit.package())
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(sum(n.endswith(".json") for n in z.namelist()), 6)
            self.assertFalse(
                any(n.endswith(("host.py", "owner.py")) for n in z.namelist())
            )
        with TemporaryDirectory() as td:
            path = Path(td) / "review.zip"
            path.write_bytes(blob)

            def cli(*args):
                return json.loads(
                    subprocess.check_output(
                        [sys.executable, "-I", "-B", str(path), *args], cwd=td
                    )
                )

            self.assertEqual(cli(), companion.audit(lambda f: (ROOT / f).read_bytes()))
            self.assertEqual(cli("--minimum", "99000"), companion.example(99000, 15000))
