"""Test the archived idle signals and costs without running the local server."""

import copy
import hashlib
import json
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_reopen_idle as idle


class IdleTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.archive = json.loads(idle.OUT.read_bytes())
        cls.trial = cls.archive["main"]
        cls.rows = idle.verified()

    def test_ledger_costs_and_decisions(self):
        self.assertEqual(len(self.rows), 48)
        expected = {
            "demo": (1320, 1891250122),
            "paced": (250, 380996362),
            "wait": (135, 240330847),
            "wake": (135, 242388841),
        }
        totals = idle.totals(self.rows)
        self.assertEqual(set(totals), set(expected))
        for mode, (opens, cpu) in expected.items():
            result = totals[mode]
            self.assertEqual((result["opens"], result["cpu"]), (opens, cpu))
            self.assertEqual((result["reads"], result["updates"]), (16, 4))
            subset = [r for r in self.rows if r["mode"] == mode]
            self.assertEqual(
                Counter(r["status"] for r in subset),
                {"closed": 2, "skip": 2, "ask": 2, "revoked": 6},
            )
            self.assertEqual({r["inbox"] for r in subset}, {"empty"})
            self.assertEqual({r["index"] for r in subset}, set(range(12)))
            self.assertEqual({r["rep"] for r in subset}, {0, 1})

    def test_correct_clock_per_event(self):
        for r in self.rows:
            i, mode = r["index"], r["mode"]
            case = self.trial["cases"][i]
            observed = case["results"][mode]
            ev = case["events"].get(mode, {})
            if r["scene"] in ("revoke", "miss", "race"):
                reference = ev["revoked"]
            elif r["scene"] in ("same", "higher"):
                reference = ev["at"]
            else:
                reference = case["cut"] + 5000
            self.assertEqual(r["reference"], reference)
            self.assertEqual(r["latency"], observed["end"] - reference)
            self.assertEqual(r["wake"], "wake" in ev)
            for key in (
                "opens",
                "cpu",
                "reads",
                "updates",
                "status",
                "inbox",
                "begin",
                "end",
            ):
                self.assertEqual(r[key], observed[key])
        # The write follows revocation by 1 ms. Using publication time here
        # would understate detection latency, even in an otherwise valid run.
        wake = {r["index"]: r for r in self.rows if r["mode"] == "wake"}
        self.assertEqual(
            [wake[i]["latency"] for i in (3, 8, 4, 7, 5, 6)], [1, 0, 219, 222, 2, 3]
        )
        self.assertEqual(
            [wake[i]["wake"] for i in (3, 8, 4, 7, 5, 6)], [1, 1, 0, 0, 1, 1]
        )
        self.assertEqual((wake[0]["opens"], wake[11]["opens"]), (23, 23))

    def test_quoted_total_and_ownership_of_restart_order(self):
        for k, c in enumerate(self.trial["cases"]):
            self.assertEqual(c["scene"], self.trial["cases"][11 - k]["scene"])
            self.assertEqual([r[2] + r[3] for r in c["rows"]], [99000, 104000, 100000])
            self.assertTrue(all(r[4] for r in c["rows"]))
            self.assertEqual(c["cut"], c["rows"][2][5])
            for ev in c["events"].values():
                if "row" in ev:
                    r = ev["row"]
                    self.assertEqual(
                        r[2] + r[3], 100001 if c["scene"] == "higher" else 100000
                    )
                    self.assertEqual(r[-1], c["cut"] + 5000)
                    if "revoked" in ev:
                        self.assertLessEqual(ev["revoked"], r[1])

    def test_raw_bundle_comparison(self):
        raw = json.dumps(self.trial).encode()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "ae70e6f699edc1f192acfd59644cfa1e8981c4b4f22690e68586583d2b158af4",
        )
        folder = Path("original")
        files = {folder / "trial.json": raw}
        for i, c in enumerate(self.trial["cases"]):
            files[folder / f"{i}.json"] = json.dumps(c).encode()
        original = Path.read_bytes
        with patch.object(
            Path, "read_bytes", lambda p: files[p] if p in files else original(p)
        ):
            self.assertEqual(idle.capture(folder), self.archive)
            files[folder / "6.json"] += b"\n"
            with self.assertRaises(ValueError):
                idle.capture(folder)
            files[folder / "trial.json"] += b"\n"
            with self.assertRaises(ValueError):
                idle.capture(folder)

    def test_reject_inconsistent_hashes(self):
        for key in ("trial_sha256", "case_sha256", "inputs"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                idle.audit(self.archive | {key: None})
        with patch.object(idle, "OUT") as bad:
            bad.read_bytes.return_value = b"{}"
            with self.assertRaises(ValueError):
                idle.verified()

    def test_semantic_reconstruction_without_raw_pin(self):
        # Exercise the decoder even when a modified trace is reserialized.
        probes = [
            (0, lambda c: c.update(scene="higher")),
            (0, lambda c: c["events"].update(demo={})),
            (0, lambda c: c["rows"][1].__setitem__(3, 0)),
            (0, lambda c: c["rows"][2].__setitem__(5, c["cut"] + 5000)),
            (0, lambda c: c["results"]["wake"].update(end=c["cut"] + 4999)),
            (0, lambda c: c["results"]["wait"].update(begin=c["cut"] - 1)),
            (1, lambda c: c["events"]["wait"]["row"].__setitem__(3, 4001)),
            (1, lambda c: c["results"]["wake"].update(inbox="ready")),
            (1, lambda c: c["results"]["demo"].update(status="skip")),
            (2, lambda c: c["results"]["demo"].update(reads=1)),
            (2, lambda c: c["events"]["wait"].update(at=c["cut"] + 200)),
            (3, lambda c: c["events"]["wake"].pop("wake")),
            (4, lambda c: c["events"]["wake"].update(wake=c["cut"] + 1050)),
            (5, lambda c: c["events"]["paced"].pop("row")),
            (5, lambda c: c["events"]["demo"].update(revoked=c["cut"] + 1300)),
            (6, lambda c: c["results"]["wait"].update(updates=1)),
            (7, lambda c: c["results"]["demo"].update(opens=-1)),
            (7, lambda c: c["results"]["demo"].update(opens=90000)),
            (7, lambda c: c["results"]["demo"].update(cpu=0)),
            (8, lambda c: c["results"]["demo"].update(cpu=10**12)),
            (9, lambda c: c["results"]["demo"].update(cpu=True)),
            (10, lambda c: c["results"].pop("demo")),
            (11, lambda c: c.update(results=dict(reversed(c["results"].items())))),
        ]
        for index, (k, mutate) in enumerate(probes):
            with self.subTest(index=index):
                trial = copy.deepcopy(self.trial)
                mutate(trial["cases"][k])
                with self.assertRaises(ValueError):
                    idle.analyze(trial)


if __name__ == "__main__":
    unittest.main()
