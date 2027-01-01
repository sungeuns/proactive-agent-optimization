import json
import unittest

from optional import catch_renew_paired as lab


class Paired(unittest.TestCase):
    def test_splits(self):
        tally = lab.verified()
        for mode in lab.MODES:
            a = tally["return"][mode]
            b = tally["first"][mode]
            self.assertEqual(
                [a["eligible"], a["hit"], a["wrong"]],
                [3, 3 if mode in ("text", "marked") else 0, 0],
            )
            self.assertEqual([b["eligible"], b["hit"], b["wrong"]], [2, 2, 0])
            self.assertEqual(a["asks"], a["hit"])
            self.assertEqual(a["incomplete"], 2 if mode in ("text", "marked") else 8)

    def test_same_evidence(self):
        buckets = {}
        for case in lab.design():
            meta, _, _, _ = case
            _page, first, update = lab.documents(case, 0)
            s = tuple(meta[:3]) + (meta[3] in ("text", "marked"),)
            self.assertEqual(buckets.setdefault(s, (first, update)), (first, update))
        self.assertEqual(len(buckets), 20)

    def test_reject_wrong_label_and_timing(self):
        for defect in ("label", "samples", "again", "shift", "source", "meta"):
            raw = json.loads(lab.OUT.read_bytes())
            row = next(x for x in raw["main"]["rows"] if x["status"] == "ask")
            if defect == "samples":
                row["samples"] = row["samples"][:4] + row["samples"][-4:]
            elif defect == "shift":
                row["shift"] += 1
            elif defect == "meta":
                row["meta"][4] = False
            else:
                row[defect] = "invalid"
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                lab.audit(raw)
