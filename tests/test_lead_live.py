"""Check stored reads, counters, pixels, private and prefiltered controls."""

import json
import subprocess
import unittest
from copy import deepcopy

from optional import lead_live as public
from optional import lead_local, lead_subset
from tools import lead_page


class Display(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.interest = lead_subset.experiment()
        cls.public = json.loads(public.OUT.read_bytes())
        cls.sub = json.loads(cls.interest.OUT.read_bytes())
        cls.local = json.loads(lead_local.OUT.read_bytes())

    def test_real_time_counts_and_uncertainty(self):
        cases = public.verify(self.public)
        for n, hits, pending in [
            (1536, [6, 14, 6, 33, 50, 50, 60], [0, 0, 0, 1, 0, 0, 0]),
            (0, [60, 60, 60, 59, 59, 60, 60], [0, 0, 0, 1, 1, 0, 0]),
        ]:
            self.assertEqual([cases[n][a]["hits"] for a in public.ARMS], hits)
            self.assertEqual([cases[n][a]["unconfirmed"] for a in public.ARMS], pending)
            for v in cases[n].values():
                self.assertEqual(v["quiet"], 4)
                self.assertEqual(v["hits"] + v["unconfirmed"] + v["miss"], 60)
                self.assertGreater(min(v["left"]), 0)
                self.assertLessEqual(v["http"], 128)

    def test_cheap_unapproved_items_displace_the_target(self):
        stats = self.interest.verify(self.sub)
        self.assertEqual(
            [stats[1536][a]["hits"] for a in self.interest.ARMS],
            [4, 8, 4, 26, 20, 20, 0, 40],
        )
        self.assertEqual(stats[0]["changed"]["unconfirmed"], 1)
        for v in stats[1536].values():
            self.assertEqual(v["quiet"], 4)
        for case, target, _ in lead_subset.cases():
            previous, current, _ = lead_subset.sample(case, target)
            approved = dict(lead_subset.grant(previous)["allowed"])
            self.assertEqual(len(approved), 20)
            cheaper = [k for k, r in current.items() if sum(r[2:4]) < 100000]
            self.assertEqual(len(cheaper), 32)
            self.assertFalse(set(approved).intersection(cheaper))

    def test_filter_reads_the_full_document(self):
        result = lead_local.verify(self.local)
        for a, hits in (("whole", 39), ("all_json", 40)):
            self.assertEqual(result[a]["hits"], hits)
            self.assertEqual(result[a]["quiet"], 4)
            self.assertEqual(result[a]["unknown"], 40 - hits)
            self.assertEqual(result[a]["chars"], 70)
            for event in self.local["rounds"]:
                body = json.loads(event["events"][a]["short"])
                self.assertEqual(body["missing"], [])
                self.assertEqual(len(body["needs_cart"]), 1)
                self.assertEqual(body["needs_cart"][0][0], event["id"])

    def test_corrupted_public_trace(self):
        original = self.public["rounds"][0]
        for path, value in [
            (["list", "at"], 1),
            (["list", "bytes"], 0),
            (["list", "visible"], 0),
            (["list", "digest"], "0" * 64),
            (["list", "cut"], False),
            (["confirm", "after"], 1),
            (["hit", 1], "wrong"),
            (["requested"], 1),
            (["accepted"], None),
        ]:
            row = deepcopy(original)
            node = row["logs"]["total"]
            for name in path[:-1]:
                node = node[name]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises((ValueError, TypeError)):
                public.audit(row, 0)

    def test_a_successful_tool_call_without_a_display_is_a_miss(self):
        r = deepcopy(self.sub["rounds"][0])
        log = r["logs"]["subset"]
        self.assertIsNotNone(log["accepted"])
        log["samples"]["states"] = [[0, "blank"]]
        score = self.interest.audit(r, 0)["subset"]
        self.assertTrue(score["coverage"])
        self.assertEqual(score["outcome"], "miss")
        log["samples"]["states"].append([20, "wrong"])
        self.assertEqual(self.interest.audit(r, 0)["subset"]["outcome"], "incorrect")

    def test_local_bytes_and_reconfirmation_required(self):
        for k, v in [
            ("page", "0" * 64),
            ("short", "{}\n"),
            ("after", 1),
            ("confirm", None),
        ]:
            data = deepcopy(self.local)
            data["rounds"][0]["events"]["whole"][k] = v
            with self.subTest(key=k), self.assertRaises(ValueError):
                lead_local.verify(data)

    def test_never_forge_approval_after_revocation(self):
        for study in [self.public, self.sub]:
            for run in study["rounds"]:
                if run["case"] == "revoked":
                    self.assertTrue(
                        all(
                            o["confirm"] is o["requested"] is o["accepted"] is None
                            for o in run["logs"].values()
                        )
                    )
        for event in self.local["rounds"]:
            if event["case"] == "revoked":
                self.assertTrue(
                    all(
                        r["confirm"] is None and r["sent"] is None
                        for r in event["events"].values()
                    )
                )

    def test_downloaded_merchant_format_matches_measured_inputs(self):
        # Match every public order, both HTML and JSON, on the same wall clock.
        entries = []
        for module, study in ((public, self.public), (self.interest, self.sub)):
            for run in study["rounds"]:
                start = run["start"]
                inp = module.inp
                previous, current, _ = inp.sample(run["case"], run["target"])
                items = [
                    {
                        "r": r,
                        "prev": inp.cost(previous[i]),
                        "cost": inp.cost(r),
                        "changed": previous[i] != r,
                    }
                    for i, r in current.items()
                ]
                views = {
                    a: public.fingerprint(inp.page(a, previous, current, start))
                    for a in (
                        "whole",
                        "all_json",
                        "changed",
                        "drop",
                        "drop_json",
                        "total",
                    )
                }
                entries.append(
                    [
                        {
                            "at": start,
                            "until": start + 2,
                            "shop": public.inp.ORIGIN,
                            "items": items,
                        },
                        views,
                    ]
                )
        subprocess.run(
            [
                "node",
                "-e",
                """
const {output}=require('./tools/lead.js'), {createHash}=require('node:crypto');
for (const [data,expected] of JSON.parse(require('node:fs').readFileSync(0,'utf8'))){
 for(const [name,hash] of Object.entries(expected)){
   const mode=({whole:'id',all_json:'id',drop_json:'drop'})[name]||name;
   const text=output(data,mode)[name.endsWith('_json')?'json':'html'];
   require('node:assert/strict').equal(createHash('sha256').update(text).digest('hex'),hash,name);
 }
}
""",
            ],
            check=True,
            input=json.dumps(entries).encode(),
            cwd=lead_page.ROOT,
        )

    def test_single_page_is_deterministic(self):
        body = lead_page.render()
        self.assertEqual(body, lead_page.DEST.read_bytes())
        self.assertNotIn(b"LEAD-TAX", body)
        self.assertNotIn(b"LEAD-PRIVATE", body)
        self.assertIn(b"default-src 'none'", body)
