"""Offline checks against the merchant's final independent prices and actual frame samples."""

import copy
import json
import unittest
import zipfile
from collections import Counter

from optional import settle_check as sc


class SettleEvidence(unittest.TestCase):
    def test_both_builds(self):
        for file in (sc.FILE, sc.RELEASE):
            raw = json.loads(file.read_bytes())
            report = sc.verify(raw, file == sc.RELEASE)
            self.assertEqual(len(report["cases"]), 12)
            totals = report["total"]
            for mode in sc.MODES:
                with self.subTest(file=file.name, mode=mode):
                    rows = [
                        r
                        for batch in raw["batches"]
                        for r in batch["rows"]
                        if r["mode"] == mode
                    ]
                    self.assertEqual(len(rows), 12)
                    self.assertEqual(totals[mode]["opportunity"], 11)
                    self.assertLessEqual(totals[mode]["strict"], totals[mode]["hit"])
                    self.assertEqual(totals[mode]["hit"] + totals[mode]["miss"], 11)
                    self.assertEqual(
                        totals[mode]["ticks"],
                        sum(len(r["frames"]["ticks"]) for r in rows),
                    )
                    stats = Counter()
                    for r in rows:
                        entry = report["cases"][r["case"]][mode]
                        final = next(
                            (
                                c
                                for c, v in zip("ABC", r["actual"], strict=True)
                                if v <= 100000
                            ),
                            None,
                        )
                        self.assertEqual(entry["goal"], final)
                        self.assertLessEqual(entry["http"], 5)
                        states = r["frames"]["states"]
                        shown = {v for _, v in states if v in ("A", "B", "C")}
                        self.assertEqual(
                            shown, {entry["seen"]} if entry["seen"] else set()
                        )
                        self.assertTrue(not entry["hit"] or entry["seen"] == final)
                        if entry["clear"] is False:
                            self.assertFalse(shown)
                        stats["http"] += len(r["traffic"])
                        stats["bytes"] += sum(
                            p["request"] + p["body"] + p["headers"]
                            for p in r["traffic"]
                        )
                    for k, v in stats.items():
                        self.assertEqual(v, totals[mode][k])

    def test_control_stays_frozen(self):
        raw = json.loads(sc.FILE.read_bytes())
        totals = sc.verify(raw)["total"]
        self.assertEqual(
            [(totals[m]["hit"], totals[m]["wrong"]) for m in sc.MODES],
            [(3, 8), (8, 3), (7, 3), (7, 3), (7, 1)],
        )
        with zipfile.ZipFile(sc.SNAP) as z:
            self.assertIsNone(z.testzip())
            self.assertNotIn(b"_rev", z.read("offerwatch-settle/offerwatch-settle.php"))
            self.assertNotEqual(
                z.read("tools/settle.py"), (sc.ROOT / "tools/settle.py").read_bytes()
            )

    def test_wrong_offer_or_response_metadata_never_passes(self):
        raw = json.loads(sc.FILE.read_bytes())
        rows = {(r["case"], r["mode"]): r for b in raw["batches"] for r in b["rows"]}
        for key, change in [
            (("raise", "data"), lambda r: r["actual"].__setitem__(0, 100000)),
            (("raise", "data"), lambda r: r["server"][0][2][-1].__setitem__(1, 1)),
            (("raise", "guard"), lambda r: r["server"][-1][2].update(clear=False)),
            (("steady", "guard"), lambda r: r["server"][-1][2].update(clear=1)),
            (("slow", "data"), lambda r: r["traffic"][4].update(rates=False)),
            (("slow", "data"), lambda r: r["traffic"][4].update(echo="other")),
            (("lost", "plain"), lambda r: r["frames"]["states"][1].__setitem__(1, "B")),
            (("steady", "plain"), lambda r: r["frames"]["ticks"].__setitem__(1, 10000)),
            (("steady", "plain"), lambda r: r["restart"].update(state="wait")),
            (("steady", "plain"), lambda r: r["gates"][0].__setitem__(3, False)),
            (("late", "guard"), lambda r: r.update(secret="extra")),
            (("open", "html"), lambda r: r["traffic"][0].update(route="list")),
            (("urgent", "plain"), lambda r: r.update(until=r["until"] + 1)),
            (("steady", "guard"), lambda r: r["result"]["alerts"][0].update(total=1)),
        ]:
            r = copy.deepcopy(rows[key])
            change(r)
            with self.subTest(key=key), self.assertRaises(ValueError):
                sc.grade(
                    r,
                    0,
                    (raw["batches"][list(sc.CASES).index(key[0]) // 4]["epoch"] + 241)
                    * 1000,
                )

    def test_dataset_substitution(self):
        for edit in (
            lambda d: d.update(plan="bad"),
            lambda d: d.update(launcher="bad"),
            lambda d: d.update(runner="bad"),
            lambda d: d["batches"][1]["rows"].pop(),
            lambda d: d["batches"][2]["rows"].reverse(),
        ):
            raw = json.loads(sc.FILE.read_bytes())
            edit(raw)
            with self.assertRaises(ValueError):
                sc.verify(raw)
