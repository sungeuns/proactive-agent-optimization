"""Cross-check the archived Reopen trial without PHP, a desktop, or a network."""

import copy
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_reopen as lab


def case_of(doc, scene, rep=0):
    return next(c for c in doc["main"][rep]["cases"] if c["scene"] == scene)


def channel(case, name):
    return next(x for x in case["lanes"] if x["mode"] == name)


class Trial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(lab.OUT.read_bytes())
        cls.rows = lab.verified()

    def test_modes_denominators_and_traffic(self):
        self.assertEqual(len(self.rows), 280)
        expected = {
            "stop": (0, 28, 20968, 0),
            "html": (2, 60, 8280, 2),
            "offers": (2, 60, 23550, 2),
            "last": (2, 60, 10046, 2),
            "text": (12, 60, 11047, 14),
            "marked": (12, 60, 28235, 14),
            "carry": (12, 60, 25384, 14),
            "once": (10, 54, 24556, 12),
            "wait": (12, 54, 24556, 14),
            "scout": (12, 88, 12162, 14),
        }
        scores = lab.totals(self.rows)
        self.assertEqual(set(scores), set(expected))
        by_key = {(r["rep"], r["scene"], r["mode"]): r for r in self.rows}
        self.assertEqual(len(by_key), 280)
        for mode, (hits, reads, volume, carts) in expected.items():
            values = scores[mode]
            self.assertEqual(
                (values["expected"], values["wrong"], values["samples"]), (14, 0, 1944)
            )
            self.assertEqual(
                (
                    values["hit"],
                    values["ack"],
                    values["reads"],
                    values["bytes"],
                    values["cart"],
                ),
                (hits, hits, reads, volume, carts),
            )
        for trial in self.doc["main"]:
            for c in trial["cases"]:
                positives = {
                    "early",
                    "late",
                    "offline",
                    "fee",
                    "first",
                    "split",
                    "overdue",
                }
                for x in c["lanes"]:
                    r = by_key[trial["rep"], c["scene"], x["mode"]]
                    self.assertEqual(r["expected"], c["scene"] in positives)
                    self.assertEqual(
                        r["samples"], sum(len(times) for _, times in x["frames"])
                    )
                    self.assertEqual(r["ack"], int(x.get("ack") == "confirmed"))
                    self.assertEqual(
                        r["cart"], int(any(z[3] == "ask" for z in x["calls"]))
                    )
                    self.assertEqual(
                        r["reads"],
                        sum(
                            v[1] in ("remember", "defer", "refresh") for v in x["calls"]
                        ),
                    )
                    self.assertEqual(
                        r["bytes"],
                        sum(
                            len(c["pages"][ref]["body"].encode())
                            for _, _, ref, _, _ in x["calls"]
                        ),
                    )
                    self.assertEqual(
                        r["ms"], x["done"] - c["cut"] if r["ack"] else None
                    )

    def test_timing_and_control_scenes(self):
        for rep in (0, 1):
            hits = {
                s: {
                    r["mode"]
                    for r in self.rows
                    if r["rep"] == rep and r["scene"] == s and r["hit"]
                }
                for s in lab.SCENES
            }
            standard = {"text", "marked", "carry", "once", "wait", "scout"}
            for scene in ("early", "offline", "fee", "split"):
                self.assertEqual(hits[scene], standard)
            self.assertEqual(hits["first"], set(lab.MODES) - {"stop"})
            self.assertEqual(hits["late"], standard - {"once"})
            self.assertFalse(any(hits[s] for s in (*lab.SCENES[7:], "overdue")))
            missing = case_of(self.doc, "missing", rep)
            self.assertNotIn("published", missing)
            self.assertEqual(missing["truth"]["cart"][-1], 100000)
            self.assertEqual(
                case_of(self.doc, "silent", rep)["truth"]["cart"][-1], 100001
            )
            self.assertEqual(case_of(self.doc, "blocked", rep)["truth"]["cart"], [400])
            for x in case_of(self.doc, "revoked", rep)["lanes"]:
                self.assertEqual((x["boot"], x["after_due"]), ("revoked", "revoked"))
                self.assertFalse(any(call[1] == "refresh" for call in x["calls"]))

    def test_expired_last_does_contain_the_peak_but_was_not_retained(self):
        for rep in (0, 1):
            c = case_of(self.doc, "late", rep)
            rows = [row.copy() for _, row in c["steps"]]
            rows[2][5] = c["cut"]
            rows[3][5] = c["cut"] + 5000
            lane = channel(c, "last")
            _, _, ref, result, _ = lane["calls"][1]
            self.assertEqual(result, "wait")
            self.assertIn("100000 + 4000", c["pages"][ref]["body"])
            self.assertEqual(lab.calls(c, lane, rows, {})[0], "incomplete")
            with self.assertRaises(ValueError):
                lab.lane(c, lane, rep, rows, True, {}, save_same=True)
            # Synthetic response only. Do not count this as an observed hit.
            alternative = copy.deepcopy(lane)
            alternative["calls"][-1][3] = "ask"
            self.assertEqual(
                lab.calls(c, alternative, rows, {}, save_same=True)[0], "ask"
            )
            with self.assertRaises(ValueError):
                lab.calls(c, alternative, rows, {})

    def test_public_peaks_use_totals_stock_and_latest_equal_witness(self):
        rows = [
            [1, 10, 100000, 1, True, 500],
            [2, 20, 99000, 1001, True, 501],
            [3, 30, 130000, 0, False, 502],
            [4, 40, 96000, 4000, True, 503],
        ]
        self.assertEqual(lab.history(rows, "text"), [rows[1][:4]])
        self.assertEqual(lab.history(rows, "last"), [])
        self.assertEqual(lab.history(rows, "offers"), [])
        rows[0][3] += 1
        self.assertEqual(lab.history(rows, "marked"), [row[:4] for row in rows[:2]])

    def test_source_hashes_and_original_bytes(self):
        self.assertEqual(
            [r["trial"] for r in self.doc["raw"]],
            [
                "8e4f0a667d6e1330418031707b13d92692fa8866f53aab0145e8c54353b9486d",
                "3a62070196b4b51fe571b50cc08e9fd6d75c43c19f3a57768da68d24e068c420",
            ],
        )
        doc = copy.deepcopy(self.doc)
        doc["raw"][0]["scenes"]["first"] = "f" * 64
        with self.assertRaises(ValueError):
            lab.audit(doc)
        doc = copy.deepcopy(self.doc)
        doc["inputs"].pop("tools/offerwatch_renew_reopen.py")
        with self.assertRaises(ValueError):
            lab.audit(doc)
        with patch.object(lab, "OUT") as broken:
            broken.read_bytes.return_value = b"{}"
            with self.assertRaises(ValueError):
                lab.verified()

    def test_raw_capture_rejects_scene_disagreement(self):
        folders = [Path("0"), Path("1")]
        raw = {
            folder / "trial.json": json.dumps(trial).encode()
            for folder, trial in zip(folders, self.doc["main"], strict=True)
        }
        for folder, trial in zip(folders, self.doc["main"], strict=True):
            for c in trial["cases"]:
                raw[folder / (c["scene"] + ".json")] = json.dumps(c).encode()
        source_bytes = Path.read_bytes
        with patch.object(
            Path, "read_bytes", lambda p: raw[p] if p in raw else source_bytes(p)
        ):
            self.assertEqual(lab.capture(folders), self.doc)
            raw[folders[1] / "missing.json"] += b" "
            with self.assertRaises(ValueError):
                lab.capture(folders)

    def test_mutations_fail_even_with_updated_raw_hashes(self):
        mutations = [
            ("early", "text", lambda c, x: x.update(crash=0)),
            ("early", "text", lambda c, x: x.update(restart=c["cut"] + 1)),
            ("early", "text", lambda c, x: x.update(duplicate="ready")),
            ("early", "text", lambda c, x: x.update(after="ready")),
            ("early", "text", lambda c, x: x.update(ack="stale")),
            ("early", "text", lambda c, x: x["evidence"].__setitem__(3, 0)),
            ("early", "text", lambda c, x: x["frames"][1].__setitem__(0, "old")),
            ("early", "text", lambda c, x: x["frames"][1][1].pop()),
            ("early", "text", lambda c, x: x["card"].update(until=c["cut"] + 5001)),
            ("early", "text", lambda c, x: x["card"].update(revision=3)),
            ("early", "text", lambda c, x: c["templates"][0].clear()),
            ("early", "text", lambda c, x: c.update(done=c["cut"] + 5000)),
            ("early", "text", lambda c, x: c["guest"].update(begin=c["cut"])),
            (
                "early",
                "text",
                lambda c, x: c.update(final=c["final"].replace("63122", "04524")),
            ),
            ("early", "text", lambda c, x: c["pages"]["4-text"].update(body="")),
            (
                "early",
                "text",
                lambda c, x: c["pages"]["3-marked"].update(time=c["cut"]),
            ),
            ("fee", "scout", lambda c, x: c["steps"][1][1].__setitem__(3, 4000)),
            ("split", "scout", lambda c, x: x["calls"].pop(0)),
            ("late", "once", lambda c, x: c.update(published=c["cut"] - 1)),
            (
                "late",
                "wait",
                lambda c, x: x["calls"][-1].__setitem__(0, c["cut"] + 799),
            ),
            ("offline", "once", lambda c, x: x.update(boot="wait")),
            ("overdue", "text", lambda c, x: x["calls"][-1].__setitem__(3, "ask")),
            ("missing", "text", lambda c, x: c.update(published=c["cut"])),
            ("revoked", "carry", lambda c, x: x.update(after_due="due")),
            ("silent", "carry", lambda c, x: x.update(cart="ready")),
            (
                "silent",
                "carry",
                lambda c, x: c["truth"].update(cart=[201, 96000, 4000, 100000]),
            ),
            ("silent", "carry", lambda c, x: c.pop("miss")),
            ("held", "carry", lambda c, x: c["steps"][1][1].__setitem__(4, True)),
            ("blocked", "text", lambda c, x: c["truth"].update(counts=[1, 1, 0])),
        ]
        for i, (scene, name, change) in enumerate(mutations):
            with self.subTest(test=i, scene=scene):
                # Copy only the scene changed here. Reissue transport digests
                # so the semantic verifier must catch the mismatch itself.
                trial = self.doc["main"][0]
                c = copy.deepcopy(case_of(self.doc, scene))
                change(c, channel(c, name))
                updated = trial | {
                    "cases": [c if v["scene"] == scene else v for v in trial["cases"]]
                }
                doc = self.doc | {
                    "main": [updated, self.doc["main"][1]],
                    "raw": [lab.raw_hashes(updated), self.doc["raw"][1]],
                }
                with self.assertRaises(ValueError):
                    lab.audit(doc)


if __name__ == "__main__":
    unittest.main()
